"""Live chats (every role): see website conversations, join one, reply, hand it back to the AI, or end it."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Chat
from app.db.session import get_db
from app.schemas import ChatReplyIn
from app.services import chats

router = APIRouter(prefix="/api/chats", tags=["live chats"])


def _chat(db: Session, cur: Current, chat_id: int) -> Chat:
    try:
        return chats.get(db, cur.org, chat_id)
    except LookupError as e:
        raise HTTPException(404, "Chat not found.") from e


def _state(db: Session, chat: Chat, after: int = 0) -> dict:
    return chats.to_dict(db, chat) | {"messages": chats.messages(db, chat, after)}


@router.get("")
def list_chats(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return chats.list_for(db, cur.org)


@router.get("/{chat_id}")
def get_chat(chat_id: int, after: int = 0, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _state(db, _chat(db, cur, chat_id), after)


def _act(fn, db: Session, cur: Current, chat_id: int, *args):
    chat = _chat(db, cur, chat_id)
    try:
        fn(db, chat, cur.user, *args)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    return _state(db, chat)


@router.post("/{chat_id}/join")
def join(chat_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _act(chats.join, db, cur, chat_id)


@router.post("/{chat_id}/reply", status_code=201)
def reply(chat_id: int, body: ChatReplyIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    chat = _chat(db, cur, chat_id)
    try:
        out = chats.reply(db, chat, cur.user, body.text)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    return out


@router.post("/{chat_id}/files", status_code=201)
async def send_file(
    chat_id: int,
    file: UploadFile = File(...),
    caption: str = Form("", max_length=500),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    """The person in the chat sends a photo or PDF to the customer."""
    from app.api.routes.public import read_upload

    chat = _chat(db, cur, chat_id)
    data = await read_upload(file)
    try:
        out = chats.send_file(db, chat, cur.user, data, file.filename or "file", caption)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e
    return out


@router.post("/{chat_id}/typing", status_code=204)
def typing(chat_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """The person in the chat is typing: the customer sees "Sam is typing…"."""
    chat = _chat(db, cur, chat_id)
    try:
        chats.agent_typing(db, chat, cur.user)
    except chats.ChatError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/{chat_id}/release")
def release(chat_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _act(chats.release, db, cur, chat_id)


@router.post("/{chat_id}/end")
def end(chat_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _act(chats.end, db, cur, chat_id)
