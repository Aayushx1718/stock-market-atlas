"""Opt-in support configuration and an FAQ-grounded assistant."""
import json
import os
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
import httpx
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/support")
FAQS = {entry["id"]: entry for entry in json.loads(
    Path(__file__).with_name("support_faq.json").read_text(encoding="utf-8")
)}


def configured_url(name):
    value = os.environ.get(name, "").strip()
    try:
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def ai_config():
    return (os.environ.get("ATLAS_SUPPORT_OPENAI_KEY", "").strip(),
            os.environ.get("ATLAS_SUPPORT_OPENAI_MODEL", "").strip())


@router.get("/config")
def config():
    number = os.environ.get("ATLAS_SUPPORT_PHONE", "").strip()
    verified = os.environ.get("ATLAS_SUPPORT_PHONE_VERIFIED") == "1"
    phone = number if verified and re.fullmatch(r"\+[1-9]\d{6,14}", number) else None
    staffed = os.environ.get("ATLAS_SUPPORT_CHAT_STAFFED") == "1"
    return {"ai": all(ai_config()),
            "chat": configured_url("ATLAS_SUPPORT_CHAT_URL") if staffed else None,
            "phone": phone,
            "hours": (os.environ.get("ATLAS_SUPPORT_PHONE_HOURS", "").strip() or None) if phone else None,
            "terms": configured_url("ATLAS_SUPPORT_TERMS_URL"),
            "privacy": configured_url("ATLAS_SUPPORT_PRIVACY_URL")}


class ChatRequest(BaseModel):
    topic: str = Field(max_length=32)
    language: Literal["english", "hinglish"] = "english"


@router.post("/chat")
def chat(request: ChatRequest):
    key, model = ai_config()
    if not key or not model:
        raise HTTPException(503, "AI chat not connected")
    faq = FAQS.get(request.topic)
    if faq is None:
        raise HTTPException(404, "No matching Atlas FAQ")
    if faq["money"]:
        return {"answer": faq[request.language], "kind": "faq"}
    language = "English" if request.language == "english" else "Hinglish (Hindi in Latin script)"
    # The browser submits an approved topic ID only. Private questions, tickets
    # and account data never become part of the provider request.
    try:
        response = httpx.post("https://api.openai.com/v1/responses",
                              headers={"Authorization": f"Bearer {key}"},
                              json={"model": model, "store": False, "max_output_tokens": 250,
                                    "instructions": f"Rephrase the supplied Atlas FAQ in {language}. Use only its facts. "
                                                    "Never give trading advice or request account or personal details.",
                                    "input": faq[request.language]}, timeout=15)
        response.raise_for_status()
        answer = " ".join(part["text"] for item in response.json()["output"]
                          if item.get("type") == "message"
                          for part in item["content"] if part.get("type") == "output_text").strip()
        if answer and len(answer) <= 1600:
            return {"answer": answer, "kind": "ai"}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return {"answer": faq[request.language], "kind": "fallback"}
