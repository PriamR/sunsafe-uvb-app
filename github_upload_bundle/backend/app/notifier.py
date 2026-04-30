from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.risk_engine import estimate_risk
from app.services import DataNotReadyError, get_latest_forecast
from app.storage import insert_notification_event, list_user_profiles


SCHEDULER_POLL_SECONDS = 60


def evaluate_daily_notifications(run_at_utc: datetime | None = None) -> dict:
    run_at = run_at_utc or datetime.now(timezone.utc)
    profiles = list_user_profiles()

    try:
        forecast = get_latest_forecast()
        predicted_uv = float(forecast["pred_uv_mean"])
        target_date = forecast["target_date"]
    except DataNotReadyError:
        predicted_uv = 0.0
        target_date = run_at.date().isoformat()

    decisions = []
    for profile in profiles:
        risk = estimate_risk(
            uv_index=predicted_uv,
            skin_type=int(profile["skin_type"]),
            exposure_fraction=float(profile["exposure_fraction"]),
        )

        threshold = float(profile["high_risk_threshold_minutes"])
        should_send = risk.time_to_burn_minutes <= threshold and predicted_uv > 0
        reason = (
            f"Predicted burn time {risk.time_to_burn_minutes:.1f} min <= threshold {threshold:.1f} min"
            if should_send
            else f"Predicted burn time {risk.time_to_burn_minutes:.1f} min above threshold {threshold:.1f} min"
        )

        event = {
            "user_id": profile["user_id"],
            "run_at_utc": run_at.isoformat(),
            "target_date": target_date,
            "predicted_uv": predicted_uv,
            "risk_level": risk.risk_level,
            "time_to_burn_minutes": risk.time_to_burn_minutes,
            "should_send": should_send,
            "reason": reason,
        }
        insert_notification_event(event)
        decisions.append(event)

    return {
        "run_at_utc": run_at.isoformat(),
        "total_profiles": len(profiles),
        "decisions": decisions,
    }


def _is_due_6am_local(profile_timezone: str, run_at: datetime) -> bool:
    local_dt = run_at.astimezone(ZoneInfo(profile_timezone))
    return local_dt.hour == 6 and local_dt.minute == 0


async def notification_scheduler_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        run_at = datetime.now(timezone.utc)
        due_profiles = []

        for profile in list_user_profiles():
            tz_name = profile.get("timezone") or "UTC"
            try:
                if _is_due_6am_local(tz_name, run_at):
                    due_profiles.append(profile)
            except Exception:
                # Skip invalid timezone entries but keep scheduler alive.
                continue

        if due_profiles:
            evaluate_daily_notifications(run_at_utc=run_at)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=SCHEDULER_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
