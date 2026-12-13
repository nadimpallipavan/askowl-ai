"""Twilio webhooks. Point your Twilio number's 'A call comes in' webhook to /voice/incoming."""

from fastapi import APIRouter, Form
from fastapi.responses import Response

from app.services import voice

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/incoming")
def voice_incoming():
    return Response(voice.incoming(), media_type="application/xml")


@router.post("/respond")
def voice_respond(SpeechResult: str = Form(""), From: str = Form(""), CallSid: str = Form("")):  # noqa: N803 (Twilio field names)
    return Response(voice.respond(SpeechResult, From, CallSid), media_type="application/xml")
