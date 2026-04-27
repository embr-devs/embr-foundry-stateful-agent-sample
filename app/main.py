"""Stateful Foundry agent on Embr.

Demonstrates the 3 Embr platform primitives wired together:
  - The compute (this FastAPI app)
  - Postgres   → maps user_id  → Foundry conversation_id (durable thread per user)
  - Redis      → per-user rate limit (10 req / 60s by default)
  - Foundry    → the model (via OpenAI SDK against /openai/v1)

Identity is faked via a `X-User-Id` header (or ?user= query param). The intent is
to show the *primitive composition*, not invent yet another auth flow.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, db, ratelimit

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        db.get_pool()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Postgres pool init deferred: %s", exc)
    ratelimit.get_redis()
    yield


app = FastAPI(title="Embr × Foundry — Stateful Agent Sample", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _resolve_user(request: Request, user_query: str | None) -> str:
    user = (
        user_query
        or request.headers.get("x-user-id")
        or request.cookies.get("user_id")
        or "anonymous"
    ).strip()
    return user[:64] or "anonymous"


@app.get("/health")
def health():
    info = {"status": "ok"}
    try:
        with db.conn() as c, c.cursor() as cur:
            cur.execute("SELECT 1")
        info["db"] = "ok"
    except Exception as exc:  # noqa: BLE001
        info["db"] = f"error: {exc}"
    r = ratelimit.get_redis()
    info["cache"] = "ok" if r is not None else "unavailable"
    return info


@app.get("/api/config")
def config_view():
    return {
        "model": os.environ.get("FOUNDRY_MODEL_DEPLOYMENT", "(unset)"),
        "rate_limit": ratelimit.DEFAULT_LIMIT,
        "rate_window_sec": ratelimit.DEFAULT_WINDOW_SEC,
        "has_db_url": bool(os.environ.get("DATABASE_URL")),
        "has_cache_url": bool(os.environ.get("CACHE_URL") or os.environ.get("REDIS_URL")),
        "has_foundry": bool(os.environ.get("FOUNDRY_BASE_URL") and os.environ.get("FOUNDRY_API_KEY")),
    }


class ChatBody(BaseModel):
    message: str


@app.post("/api/chat")
def chat(body: ChatBody, request: Request, user: str | None = Query(default=None)):
    user_id = _resolve_user(request, user)
    decision = ratelimit.check_and_consume(user_id)
    if not decision.allowed:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "error": "rate_limited",
                "remaining": 0,
                "reset_at": decision.reset_at,
            },
        )

    cid = db.get_user_conversation(user_id)
    if cid is None:
        cid = agent.create_conversation()
        db.upsert_user_conversation(user_id, cid)

    try:
        reply = agent.respond(cid, body.message)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Foundry call failed")
        raise HTTPException(status_code=502, detail=f"foundry_error: {exc}") from exc

    return {
        "user_id": user_id,
        "conversation_id": cid,
        "reply": reply,
        "rate": {"remaining": decision.remaining, "reset_at": decision.reset_at},
    }


@app.get("/api/me/conversation")
def my_conversation(request: Request, user: str | None = Query(default=None)):
    user_id = _resolve_user(request, user)
    cid = db.get_user_conversation(user_id)
    if not cid:
        return {"user_id": user_id, "conversation_id": None, "items": []}
    return {
        "user_id": user_id,
        "conversation_id": cid,
        "items": agent.list_messages(cid),
    }


@app.delete("/api/me/conversation")
def reset_my_conversation(request: Request, user: str | None = Query(default=None)):
    user_id = _resolve_user(request, user)
    cid = db.get_user_conversation(user_id)
    if cid:
        agent.delete_conversation(cid)
        db.clear_user_conversation(user_id)
    return {"user_id": user_id, "cleared": bool(cid)}


@app.get("/api/admin/users")
def list_users(limit: int = 50):
    return {"users": db.all_user_conversations(limit)}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))
