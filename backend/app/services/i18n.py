"""What customers see and hear, in English and Spanish.

Fixed sentences are written by hand (never machine-translated). Text the business wrote itself
(greeting, services, intake questions) is translated on the server and cached, see business_text().
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.services import translate

TEXT = {
    "en": {
        "handoff": "I don't have that detail yet, so I've passed your question to our team. The right person will "
        "get back to you.",
        "handoff_partial": "I've passed your message to our team so they can confirm the rest.",
        "handoff_more": "Got it, I've added that for the team. They'll see the whole conversation.",
        "complaint": "I'm really sorry about that. I've passed this to our team right away so a person can look "
        "into it and make it right.",
        "langs": "I can chat with you in {langs}. Just write in the language you prefer. How can I help?",
        "langs_any": "I can chat in {langs}, and in the website chat I can also reply in most other languages: "
        "just write in yours. How can I help?",
        "clarify": "Happy to help! Could you tell me a little more about what you're looking for?",
        "waiting": "Your message is with our team, and they'll reply here or by email as soon as they can. "
        "In the meantime, I'm happy to answer anything else.",
        "contact_saved": "Thanks! Our team will get back to you at {contact}.",
        "clarify_topics": "Happy to help! I can answer questions about {topics}. What would you like to know?",
        "guardrail": "I'm here to help with questions about our business, so I can't do that. What would you like "
        "to know?",
        "private_removed": "For your safety I removed the card or ID number from your message, so it isn't stored. "
        "Please don't share it in chat; our team will never ask for it here.",
        "human": "I'll let our team know you'd like to talk to a person.",
        "routed": "{name} from our team will be with you in a moment.",
        "file_received": "Thanks, I've got your file. I can't open files myself, so I've passed it to our team.",
        "action_ask": "Sure, I can check that for you. What's your {label}?",
        "action_again": "That doesn't look like a {label}. Could you check it and send it again?",
        "action_failed": "I couldn't check that right now, sorry. I'll pass it to our team so they can look it up.",
        "queued": "Everyone on our team is helping other customers right now. Leave your email or phone number "
        "below and we'll get back to you as soon as someone is free.",
        "call_offer_team": "I don't have that information. Would you like me to pass you to our team, "
        "or is there something else I can help with?",
        "call_offer_declined": "No problem. What else can I help you with?",
        "empty": "I don't have any information loaded yet, so I'll pass this to our team.",
        "book_start": "Sure, let's find you a time. Pick a service below.",
        "book_change": "To change or cancel, use the link in your booking confirmation email. Or leave your email "
        "or phone below and the team will sort it out for you.",
        "book_closed": "Booking online isn't available in this chat. Leave your email or phone below and the team "
        "will get back to you to find a time.",
        "chat_greeting": "Hi! I'm the {name} assistant. How can I help?",
        # phone
        "call_greeting": "Hi, thanks for calling {name}. I'm the virtual assistant. How can I help you today?",
        "call_no_input": "I didn't hear anything. Please call back any time. Goodbye.",
        "call_again": "Sorry, I didn't catch that. Could you say it again?",
        "call_bye": "Thanks for calling. Have a great day. Goodbye.",
        "call_more": "Is there anything else I can help you with?",
        "call_later": " Please call back later. Goodbye.",
        "call_unavailable": "Thanks for calling {name}. Our assistant is not available right now.",
        "call_time_limit": "We've reached the time limit for this call.",
        "call_ticket_transfer": "{lead} Your ticket number is {id}.",
        "call_ticket_callback": "{lead} Our team will call you back shortly. Your ticket number is {id}. Goodbye.",
        "call_intake_one": "one quick question",
        "call_intake_many": "{n} quick questions",
        "call_intake_intro": "{lead} Before I pass this on, I have {how_many}.",
        "call_intake_missed": "Sorry, I didn't catch that.",
        "call_thanks": "Thank you.",
        "call_noted": "Thank you, I've noted that.",
        "call_options": "You can say: {options}.",
        "or": "or",
        # office hours
        "hours_today": "today at {time}",
        "hours_tomorrow": "tomorrow at {time}",
        "hours_weekday": "on {day} at {time}",
        "hours_date": "on {day}, {month} {date} at {time}",
        "hours_soon": "as soon as we're back",
        "hours_closed": "We're closed right now. We'll be back {when}.",
        "hours_closed_for": "We're closed right now ({note}). We'll be back {when}.",
        "hours_open_until": "Yes, we're open now until {time}.",
        "hours_team_back": "Our team is away right now and will get back to you {when}.",
        "call_ticket_after_hours": "{lead} Our team is away right now and will call you back {when}. "
        "Your ticket number is {id}. Goodbye.",
        # booking
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "months": [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],  # fmt: skip
        "when": "{day}, {month} {date} at {time}",
        "email_subject": "Booked: {service} at {business}, {when}",
        "email_heading": "You're booked at {business}",
        "email_hi": "Hi {name}, your booking is confirmed.",
        "email_change": "Need to change or cancel? Use the button below, or reply to this email.",
        "email_button": "Change or cancel",
        "reminder_subject": "Reminder: {service} at {business}, {when}",
        "reminder_heading": "See you soon at {business}",
        "reminder_hi": "Hi {name}, this is a reminder of your booking.",
        "reminder_text": "Hi {name},\n\nThis is a reminder of your booking.\n\n{service}\n{when} ({tz})\n{business}\n\n"
        "Need to change or cancel? {link}\n",
        "email_footer": "You booked through the {business} assistant.",
        "email_text": "Hi {name},\n\nYour booking is confirmed.\n\n{service}\n{when} ({tz})\n{business}\n\n"
        "Need to change or cancel? {link}\n",
    },
    "es": {
        "handoff": "Todavía no tengo ese dato, así que le pasé su pregunta a nuestro equipo. La persona indicada le "
        "responderá pronto.",
        "handoff_partial": "Le pasé su mensaje a nuestro equipo para que confirme lo demás.",
        "handoff_more": "Entendido, lo agregué para el equipo. Verán toda la conversación.",
        "complaint": "Lo siento mucho. Ya se lo pasé a nuestro equipo para que una persona lo revise y lo resuelva.",
        "langs": "Puedo conversar en {langs}. Escriba en el idioma que prefiera. ¿En qué puedo ayudarle?",
        "langs_any": "Puedo conversar en {langs}, y en el chat del sitio web también puedo responder en la "
        "mayoría de los idiomas: escriba en el suyo. ¿En qué puedo ayudarle?",
        "clarify": "¡Con gusto le ayudo! ¿Me puede contar un poco más sobre lo que busca?",
        "waiting": "Su mensaje ya está con nuestro equipo y le responderán aquí o por correo lo antes posible. "
        "Mientras tanto, con gusto respondo cualquier otra pregunta.",
        "contact_saved": "¡Gracias! Nuestro equipo le contactará en {contact}.",
        "clarify_topics": "¡Con gusto le ayudo! Puedo responder preguntas sobre {topics}. ¿Qué le gustaría saber?",
        "guardrail": "Estoy aquí para ayudar con preguntas sobre nuestro negocio, así que no puedo hacer eso. "
        "¿Qué le gustaría saber?",
        "private_removed": "Por su seguridad quité el número de tarjeta o identificación de su mensaje, así que no se "
        "guarda. Por favor no lo comparta en el chat; nuestro equipo nunca se lo pedirá aquí.",
        "human": "Claro. Le aviso a nuestro equipo que desea hablar con una persona.",
        "routed": "{name}, de nuestro equipo, le atenderá en un momento.",
        "file_received": "Gracias, recibí su archivo. No puedo abrir archivos, así que se lo pasé a nuestro equipo.",
        "action_ask": "Claro, puedo comprobarlo. ¿Cuál es su {label}?",
        "action_again": "Eso no parece un {label}. ¿Podría revisarlo y enviarlo de nuevo?",
        "action_failed": "No pude comprobarlo ahora, lo siento. Se lo paso a nuestro equipo para que lo revise.",
        "queued": "Todo nuestro equipo está ayudando a otros clientes en este momento. Deje su correo o teléfono "
        "abajo y le responderemos en cuanto alguien esté disponible.",
        "call_offer_team": "No tengo esa información. ¿Quiere que lo comunique con nuestro equipo, "
        "o hay algo más en que pueda ayudarle?",
        "call_offer_declined": "Muy bien. ¿En qué más puedo ayudarle?",
        "empty": "Todavía no tengo información cargada, así que le paso esto a nuestro equipo.",
        "book_start": "Claro, busquemos un horario. Elija un servicio abajo.",
        "book_change": "Para cambiar o cancelar, use el enlace de su correo de confirmación. O deje su correo o "
        "teléfono abajo y el equipo lo resolverá.",
        "book_closed": "No se pueden reservar citas en este chat. Deje su correo o teléfono abajo y el equipo "
        "le responderá para buscar un horario.",
        "chat_greeting": "¡Hola! Soy el asistente de {name}. ¿En qué le puedo ayudar?",
        "call_greeting": "Hola, gracias por llamar a {name}. Soy el asistente virtual. ¿En qué le puedo ayudar hoy?",
        "call_no_input": "No escuché nada. Llámenos cuando quiera. Adiós.",
        "call_again": "Perdón, no le entendí. ¿Me lo puede repetir?",
        "call_bye": "Gracias por llamar. Que tenga un buen día. Adiós.",
        "call_more": "¿Hay algo más en lo que le pueda ayudar?",
        "call_later": " Por favor, llame más tarde. Adiós.",
        "call_unavailable": "Gracias por llamar a {name}. Nuestro asistente no está disponible en este momento.",
        "call_time_limit": "Llegamos al tiempo máximo de esta llamada.",
        "call_ticket_transfer": "{lead} Su número de caso es {id}.",
        "call_ticket_callback": "{lead} Nuestro equipo le devolverá la llamada pronto. "
        "Su número de caso es {id}. Adiós.",
        "call_intake_one": "una pregunta rápida",
        "call_intake_many": "{n} preguntas rápidas",
        "call_intake_intro": "{lead} Antes de pasarlo, tengo {how_many}.",
        "call_intake_missed": "Perdón, no le entendí.",
        "call_thanks": "Gracias.",
        "call_noted": "Gracias, ya lo anoté.",
        "call_options": "Puede decir: {options}.",
        "or": "o",
        "hours_today": "hoy a las {time}",
        "hours_tomorrow": "mañana a las {time}",
        "hours_weekday": "el {day} a las {time}",
        "hours_date": "el {day} {date} de {month} a las {time}",
        "hours_soon": "en cuanto volvamos",
        "hours_closed": "En este momento estamos cerrados. Volvemos {when}.",
        "hours_closed_for": "En este momento estamos cerrados ({note}). Volvemos {when}.",
        "hours_open_until": "Sí, estamos abiertos ahora hasta las {time}.",
        "hours_team_back": "Nuestro equipo no está disponible ahora y le responderá {when}.",
        "call_ticket_after_hours": "{lead} Nuestro equipo no está disponible ahora y le devolverá la llamada "
        "{when}. Su número de caso es {id}. Adiós.",
        "days": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
        "months": [
            "enero",
            "febrero",
            "marzo",
            "abril",
            "mayo",
            "junio",
            "julio",
            "agosto",
            "septiembre",
            "octubre",
            "noviembre",
            "diciembre",
        ],  # fmt: skip
        "when": "{day} {date} de {month} a las {time}",
        "email_subject": "Cita confirmada: {service} en {business}, {when}",
        "email_heading": "Su cita en {business} está confirmada",
        "email_hi": "Hola {name}, su cita está confirmada.",
        "email_change": "¿Necesita cambiarla o cancelarla? Use el botón de abajo o responda a este correo.",
        "email_button": "Cambiar o cancelar",
        "reminder_subject": "Recordatorio: {service} en {business}, {when}",
        "reminder_heading": "Le esperamos en {business}",
        "reminder_hi": "Hola {name}, le recordamos su cita.",
        "reminder_text": "Hola {name}:\n\nLe recordamos su cita.\n\n{service}\n{when} ({tz})\n{business}\n\n"
        "¿Necesita cambiarla o cancelarla? {link}\n",
        "email_footer": "Reservó con el asistente de {business}.",
        "email_text": "Hola {name}:\n\nSu cita está confirmada.\n\n{service}\n{when} ({tz})\n{business}\n\n"
        "¿Necesita cambiarla o cancelarla? {link}\n",
    },
}

# Said in Spanish after the English greeting. Callers can press 2 or just say "español".
SPANISH_OFFER = "Si prefiere hablar en español, diga español, u oprima el dos."

# Machine translation of the handoff note, shown under a translated answer
TRANSLATED_NOTE = {"es": "(Traducido automáticamente del inglés.)"}
ONLY_ENGLISH = {"es": "Esta información solo está disponible en inglés:"}


# Messages from form checks, for Spanish visitors. Exact sentences, then "Prefix: detail" ones.
ERRORS = {
    "es": {
        "Please enter an email address or a phone number.": "Escriba un correo electrónico o un número de teléfono.",
        "That service isn't available. Please choose another.": "Ese servicio no está disponible. Elija otro.",
        "Please enter a name for the booking.": "Escriba un nombre para la cita.",
        "That time has already passed. Please pick a time in the future.": "Ese horario ya pasó. Elija otro.",
        "Sorry, that time was just taken or isn't available. Please pick another time.": "Lo sentimos, ese "
        "horario se acaba de ocupar o no está disponible. Elija otro.",
        "Another appointment is already booked at that time.": "Ya hay otra cita a esa hora.",
        "Booking isn't available.": "Las citas en línea no están disponibles.",
        "Too many questions. Please wait a minute.": "Demasiadas preguntas. Espere un minuto, por favor.",
    }
}
ERROR_PREFIXES = {
    "es": [
        ("Please answer: ", "Por favor responda: "),
        ("Please enter a valid email address for: ", "Escriba un correo válido para: "),
        ("Please enter a valid phone number for: ", "Escriba un teléfono válido para: "),
        ("Please pick one of the options for: ", "Elija una de las opciones para: "),
    ]
}


def error(lang: str, message: str) -> str:
    if lang == "en":
        return message
    table = ERRORS.get(lang, {})
    if message in table:
        return table[message]
    for en, other in ERROR_PREFIXES.get(lang, []):
        if message.startswith(en):
            return other + business_text(message[len(en) :], lang)
    return message


def org_languages(org) -> list[str]:
    """Languages this business answers in. Spanish needs translation to be available on the server."""
    from app.services import language

    langs = [x for x in (org.languages or "en").split(",") if x in language.SUPPORTED]
    if "es" in langs and not translate.available():
        langs.remove("es")
    return ["en"] + [x for x in langs if x != "en"]


def t(lang: str, key: str, **values) -> str:
    table = TEXT.get(lang) or TEXT["en"]
    text = table.get(key, TEXT["en"][key])
    return text.format(**values) if values and isinstance(text, str) else text


def say(lang: str, key_or_text: str, **values) -> str:
    """A fixed message (a key of TEXT, or English text) in any language: English and Spanish from the
    tables, other languages translated by the AI (English if that isn't possible)."""
    text = t(lang, key_or_text, **values) if key_or_text in TEXT["en"] else key_or_text
    if lang in TEXT:
        return text
    from app.services import language

    return translate.ai_translate(text, "English", language.name(lang)) or text


def business_text(text: str | None, lang: str) -> str:
    """Text the business wrote in English, in the customer's language when it can be translated safely."""
    if not text or lang == "en":
        return text or ""
    return translate.translate(text, "en", lang) or text


def time_label(dt: datetime, tz: ZoneInfo, lang: str) -> str:
    local = dt.astimezone(tz)
    if lang == "es":
        return local.strftime("%H:%M")
    return local.strftime("%I:%M %p").lstrip("0")


def day_label(d, lang: str) -> str:
    days, months = t(lang, "days"), t(lang, "months")
    if lang == "es":
        return f"{days[d.weekday()][:3]} {d.day} {months[d.month - 1][:3]}"
    return f"{days[d.weekday()][:3]} {months[d.month - 1][:3]} {d.day}"


def when(dt: datetime, tz: ZoneInfo, lang: str) -> str:
    local = dt.astimezone(tz)
    days, months = t(lang, "days"), t(lang, "months")
    return t(lang, "when", day=days[local.weekday()], month=months[local.month - 1], date=local.day,
             time=time_label(dt, tz, lang))  # fmt: skip
