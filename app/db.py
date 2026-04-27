"""Postgres helpers for the user → Foundry-conversation mapping."""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

_POOL: ConnectionPool | None = None


def _dsn() -> str:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError(
            "DATABASE_URL not set. On Embr this is auto-injected when "
            "`database.enabled: true` is configured in embr.yaml."
        )
    return dsn


def get_pool() -> ConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = ConnectionPool(_dsn(), min_size=1, max_size=4, open=False)
        _POOL.open()
        _POOL.wait()
        logger.info("Postgres pool opened")
    return _POOL


@contextmanager
def conn() -> Iterator[psycopg.Connection]:
    pool = get_pool()
    with pool.connection() as c:
        yield c


def get_user_conversation(user_id: str) -> str | None:
    with conn() as c, c.cursor() as cur:
        cur.execute(
            "SELECT conversation_id FROM user_conversations WHERE user_id = %s",
            (user_id,),
        )
        row = cur.fetchone()
        return row[0] if row else None


def upsert_user_conversation(user_id: str, conversation_id: str) -> None:
    with conn() as c, c.cursor() as cur:
        cur.execute(
            """
            INSERT INTO user_conversations (user_id, conversation_id)
            VALUES (%s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET conversation_id = EXCLUDED.conversation_id,
                updated_at = now()
            """,
            (user_id, conversation_id),
        )
        c.commit()


def clear_user_conversation(user_id: str) -> None:
    with conn() as c, c.cursor() as cur:
        cur.execute("DELETE FROM user_conversations WHERE user_id = %s", (user_id,))
        c.commit()


def all_user_conversations(limit: int = 50) -> list[dict[str, str]]:
    with conn() as c, c.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, conversation_id, updated_at
              FROM user_conversations
             ORDER BY updated_at DESC
             LIMIT %s
            """,
            (limit,),
        )
        rows = cur.fetchall()
        return [
            {"user_id": r[0], "conversation_id": r[1], "updated_at": r[2].isoformat()}
            for r in rows
        ]
