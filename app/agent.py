"""Foundry agent helpers — Responses + Conversations API."""

from __future__ import annotations

import logging
import os

from openai import OpenAI

logger = logging.getLogger(__name__)

SYSTEM_INSTRUCTIONS = (
    "You are a friendly assistant in a stateful Embr × Foundry sample app. "
    "Each user has a persistent server-side conversation thread that is "
    "remembered across page reloads, restarts, and devices. When the user "
    "asks what they told you earlier, you should be able to answer."
)


def _client() -> OpenAI:
    base_url = os.environ["FOUNDRY_BASE_URL"]
    api_key = os.environ["FOUNDRY_API_KEY"]
    return OpenAI(base_url=base_url, api_key=api_key)


def _model() -> str:
    return os.environ.get("FOUNDRY_MODEL_DEPLOYMENT", "gpt-4.1-mini")


def create_conversation() -> str:
    cid = _client().conversations.create().id
    logger.info("Created conversation %s", cid)
    return cid


def delete_conversation(conversation_id: str) -> None:
    try:
        _client().conversations.delete(conversation_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to delete conversation %s: %s", conversation_id, exc)


def respond(conversation_id: str, user_message: str) -> str:
    resp = _client().responses.create(
        model=_model(),
        conversation=conversation_id,
        instructions=SYSTEM_INSTRUCTIONS,
        input=[{"role": "user", "content": user_message}],
    )
    return resp.output_text or ""


def list_messages(conversation_id: str) -> list[dict]:
    items = _client().conversations.items.list(conversation_id, order="asc")
    out: list[dict] = []
    for item in items:
        d = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        out.append(
            {
                "id": d.get("id"),
                "type": d.get("type"),
                "role": d.get("role"),
                "content": d.get("content"),
            }
        )
    return out
