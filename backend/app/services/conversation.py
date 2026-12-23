"""One customer message in, AskOwl's reply out. Shared by the website chat and the messaging apps
(WhatsApp, Messenger, Instagram), so they all answer the same way.

The caller has already found or started the chat and saved the customer's message.
"""

import re

from sqlalchemy.orm import Session

from app.db.models import Chat, Organization
from app.services import actions, booking, chats, i18n, language, llm, office, rag, tickets


def any_language(org: Organization) -> bool:
    return bool(org.any_language) and llm.is_enabled()


def choose_lang(org: Organization, chat: Chat | None, text: str, hint: str | None = None) -> str:
    """The language to answer in. English and Spanish as before; with "answer in the customer's language"
    on, any language the message is clearly written in. A short unclear message ("ok", "2") keeps the
    conversation's language."""
    allowed = i18n.org_languages(org)
    lang = language.pick(text, hint, allowed) if len(allowed) > 1 else "en"
    if not any_language(org):
        return lang
    found = language.detect_any(text)
    if found and found not in allowed:
        return found
    if found is None and chat and chat.lang and chat.lang not in allowed:
        return chat.lang
    return lang


def respond(db: Session, org: Organization, chat: Chat, text: str, lang: str, booking_form: bool = True) -> dict:
    """AskOwl's reply to the customer's message (already saved). Returns what the widget needs:
    answer (None while a person is in the chat), handoff, human, booking, ticket_id, message_id, routing…"""
    if chat.status == "human":  # someone from the team is in the chat: AskOwl stays quiet
        return {"answer": None, "handoff": False, "human": True}

    if chat.status == "waiting":  # the team already has this conversation
        waiting = _while_waiting(db, org, chat, text, lang)
        if waiting is not None:
            m = chats.add(db, chat, "ai", waiting)
            return {"answer": waiting, "handoff": False, "message_id": m.id}

    if rag.complaint(text) and chat.pending_action_id:  # an unhappy customer: no more "what's your order number?"
        chat.pending_action_id = None
        db.commit()
    looked_up = None if rag.complaint(text) else actions.handle(db, org, chat, text, lang)
    if looked_up is not None:  # an order or account lookup (or a question for its number)
        m = chats.add(db, chat, "ai", looked_up)
        return {"answer": looked_up, "handoff": False, "message_id": m.id, "action": True}

    last = next((t for role, t in reversed(chats.history(db, chat)) if role == "assistant"), "")
    wants = booking.wants_booking(text) or booking.day_reply(text, last) or booking.yes_to_booking(text, last)
    if booking_form and booking.is_open(db, org) and wants:
        reply = i18n.say(lang, "book_start")  # the widget opens its booking form
        m = chats.add(db, chat, "ai", reply)
        return {"answer": reply, "handoff": False, "booking": True, "message_id": m.id}

    if booking.change_request(text):
        # Change or cancel: the link in their confirmation email does it, or the team does.
        answer = rag.Answer(question=text, answer=i18n.say(lang, "book_change"), confidence=0.0, handoff=True,
                            lang=lang, mode="booking_change")
    elif booking.wants_booking(text) and not booking.is_open(db, org):
        # Online booking is off: say so plainly (never promise times) and pass it to the team.
        answer = rag.Answer(question=text, answer=i18n.say(lang, "book_closed"), confidence=0.0, handoff=True,
                            lang=lang, mode="booking_off")
    else:
        answer = rag.answer(db, org, text, lang, channel="chat", history=chats.history(db, chat))
    if answer.handoff and chat.status in ("waiting", "human") and answer.mode not in ("complaint",) \
            and not rag.wants_human(text):
        # The team already has this conversation: don't repeat the hand-off sentence, just confirm it's added
        more = i18n.say(lang, "handoff_more")
        partial = i18n.say(lang, "handoff_partial")
        answer.answer = answer.answer.replace(partial, more) if partial in answer.answer else more
    ticket = tickets.create(db, org, answer, channel=chat.channel or "web", chat_id=chat.id)
    m = chats.add(db, chat, "ai", answer.answer, ticket_id=ticket.id)
    out: dict = {
        "answer": answer.answer,
        "handoff": answer.handoff,
        "ticket_id": ticket.id,
        "message_id": m.id,
        "translated": answer.translated,
        "sources": [{"source": x["source"], "section": x["section"]} for x in answer.sources],
    }
    if answer.handoff and chat.status == "ai":
        chat.status = "waiting"  # shows at the top of the team's Inbox
        db.commit()
        if not office.is_closed(org):  # after hours the customer is told when the team is back instead
            from app.services import routing

            note = routing.customer_note(
                org, getattr(ticket, "routed_to", None), lang if lang in ("en", "es") else "en"
            )
            note = i18n.say(lang, note) if lang not in ("en", "es") else note
            chats.add(db, chat, "system", note)
            out["routing"] = note
            out["routed_person"] = getattr(ticket, "routed_to", None) is not None  # a named person is coming
    if answer.handoff and office.is_closed(org):
        back = office.team_back(org, lang if lang in ("en", "es") else "en")
        out["after_hours"] = i18n.say(lang, back) if lang not in ("en", "es") else back
    if answer.handoff and not _asked_for_contact(db, chat, ticket.id):
        out["contact_key"] = tickets.contact_key(ticket.id)  # lets this visitor leave an email or phone
    return out


def _asked_for_contact(db: Session, chat: Chat, current_ticket: int) -> bool:
    """The visitor already left their details, or was already shown the form in this chat: don't show it again."""
    if chat.visitor_contact:
        return True
    from sqlalchemy import func, select

    from app.db.models import Ticket

    earlier = db.scalar(select(func.count(Ticket.id)).where(Ticket.chat_id == chat.id, Ticket.id != current_ticket,
                                                           Ticket.status != "ai_resolved"))  # fmt: skip
    return bool(earlier)


_EMAIL_IN = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_IN = re.compile(r"(?<![\w])\+?\d[\d\s().-]{6,18}\d(?![\w])")
_WAITING = re.compile(
    r"\b(when will (they|someone|you|anyone|the team|somebody) (reply|respond|answer|get back|call|contact|be here)"
    r"|how long (will|until|do i|does it|is the wait|till)|still waiting|any (update|news)|hurry( up)?"
    r"|is (anyone|someone|somebody) (coming|there|going to reply)|i'?m waiting|waiting for (a|an|the|someone|your)"
    r"|cu[aá]ndo (me )?(responden|contestan|llaman)|sigo esperando)\b",
    re.I,
)


def _while_waiting(db: Session, org: Organization, chat: Chat, text: str, lang: str) -> str | None:
    """While the team has the conversation: an email or phone number typed in the chat is saved as the
    customer's contact details, and "when will they reply?" gets a straight answer instead of a search."""
    email = _EMAIL_IN.search(text)
    phone = None if email else _PHONE_IN.search(text)
    contact = (email or phone).group(0).strip() if (email or phone) else ""
    if contact:
        from sqlalchemy import select

        from app.db.models import Ticket

        waiting = db.scalars(select(Ticket).where(Ticket.chat_id == chat.id, Ticket.status == "handoff")).all()
        saved = False
        for t in waiting:  # every open question in this conversation gets the contact details
            try:
                tickets.add_contact(db, org, t.id, tickets.contact_key(t.id), chat.visitor_name or "", contact, {})
                saved = True
            except tickets.TicketError:
                pass
        if saved:
            chat.visitor_contact = contact
            db.commit()
            return i18n.say(lang, "contact_saved").format(contact=contact)
    if _WAITING.search(text):
        if office.is_closed(org):
            back = office.team_back(org, lang if lang in ("en", "es") else "en")
            return i18n.say(lang, "waiting") + " " + (i18n.say(lang, back) if lang not in ("en", "es") else back)
        return i18n.say(lang, "waiting")
    return None
