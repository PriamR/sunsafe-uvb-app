from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app.config import DB_PATH


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS user_profiles (
    user_id TEXT PRIMARY KEY,
    timezone TEXT NOT NULL,
    skin_type INTEGER NOT NULL,
    exposure_fraction REAL NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    push_subscription_json TEXT NOT NULL,
    high_risk_threshold_minutes REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_exposure_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    event_time_utc TEXT NOT NULL,
    minutes_outdoors REAL NOT NULL,
    sunscreen_spf INTEGER NOT NULL,
    notes TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES user_profiles(user_id)
);

CREATE TABLE IF NOT EXISTS notification_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    run_at_utc TEXT NOT NULL,
    target_date TEXT NOT NULL,
    predicted_uv REAL NOT NULL,
    risk_level TEXT NOT NULL,
    time_to_burn_minutes REAL NOT NULL,
    should_send INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES user_profiles(user_id)
);
"""


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(SCHEMA_SQL)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_user_profile(payload: dict) -> dict:
    now = _now_utc_iso()
    with get_connection() as conn:
        existing = conn.execute("SELECT user_id, created_at FROM user_profiles WHERE user_id = ?", (payload["user_id"],)).fetchone()
        created_at = existing["created_at"] if existing else now

        conn.execute(
            """
            INSERT INTO user_profiles (
                user_id, timezone, skin_type, exposure_fraction, latitude, longitude,
                push_subscription_json, high_risk_threshold_minutes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                timezone = excluded.timezone,
                skin_type = excluded.skin_type,
                exposure_fraction = excluded.exposure_fraction,
                latitude = excluded.latitude,
                longitude = excluded.longitude,
                push_subscription_json = excluded.push_subscription_json,
                high_risk_threshold_minutes = excluded.high_risk_threshold_minutes,
                updated_at = excluded.updated_at
            """,
            (
                payload["user_id"],
                payload["timezone"],
                payload["skin_type"],
                payload["exposure_fraction"],
                payload["latitude"],
                payload["longitude"],
                payload["push_subscription_json"],
                payload["high_risk_threshold_minutes"],
                created_at,
                now,
            ),
        )

    return get_user_profile(payload["user_id"])


def get_user_profile(user_id: str) -> dict | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def list_user_profiles() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM user_profiles ORDER BY user_id ASC").fetchall()
        return [dict(row) for row in rows]


def insert_notification_event(event: dict) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO notification_events (
                user_id, run_at_utc, target_date, predicted_uv, risk_level,
                time_to_burn_minutes, should_send, reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["user_id"],
                event["run_at_utc"],
                event["target_date"],
                event["predicted_uv"],
                event["risk_level"],
                event["time_to_burn_minutes"],
                1 if event["should_send"] else 0,
                event["reason"],
                _now_utc_iso(),
            ),
        )


def insert_exposure_event(payload: dict) -> dict:
    created_at = _now_utc_iso()
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO user_exposure_events (
                user_id, event_time_utc, minutes_outdoors, sunscreen_spf, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload["user_id"],
                payload["event_time_utc"],
                payload["minutes_outdoors"],
                payload["sunscreen_spf"],
                payload["notes"],
                created_at,
            ),
        )
        event_id = cursor.lastrowid

    return get_exposure_event(int(event_id))


def get_exposure_event(event_id: int) -> dict:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM user_exposure_events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise ValueError(f"Exposure event not found: id={event_id}")
        return dict(row)


def list_exposure_events(user_id: str, limit: int = 200) -> list[dict]:
    safe_limit = max(1, min(limit, 1000))
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM user_exposure_events
            WHERE user_id = ?
            ORDER BY event_time_utc DESC, id DESC
            LIMIT ?
            """,
            (user_id, safe_limit),
        ).fetchall()
        return [dict(row) for row in rows]
