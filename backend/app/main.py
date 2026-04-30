from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.notifier import evaluate_daily_notifications, notification_scheduler_loop
from app.risk_engine import estimate_risk
from app.schemas import (
    DailyWeatherRow,
    ExposureEventCreateRequest,
    ExposureEventResponse,
    ForecastResponse,
    HealthResponse,
    HourlyTimelineResponse,
    LatestConditionsResponse,
    NotificationDecision,
    NotificationRunResponse,
    RiskRequest,
    RiskResponse,
    UserProfileResponse,
    UserProfileUpsertRequest,
    WearableSensorFeedResponse,
)
from app.services import (
    DataNotReadyError,
    get_live_forecast,
    get_live_historical_daily,
    get_historical_daily,
    get_hourly_timeline,
    get_live_conditions,
    get_latest_conditions,
    get_latest_forecast,
    get_wearable_sensor_feed,
)
from app.storage import get_user_profile, init_db, upsert_user_profile
from app.storage import insert_exposure_event, list_exposure_events

APP_NAME = "Sunburn and Vitamin D Backend"
DISCLAIMER = "Educational estimate only. Not medical advice."

app = FastAPI(title=APP_NAME, version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_scheduler_task: asyncio.Task | None = None
_scheduler_stop_event: asyncio.Event | None = None


@app.on_event("startup")
async def startup_event() -> None:
    global _scheduler_task, _scheduler_stop_event
    init_db()
    _scheduler_stop_event = asyncio.Event()
    _scheduler_task = asyncio.create_task(notification_scheduler_loop(_scheduler_stop_event))


@app.on_event("shutdown")
async def shutdown_event() -> None:
    global _scheduler_task, _scheduler_stop_event
    if _scheduler_stop_event is not None:
        _scheduler_stop_event.set()
    if _scheduler_task is not None:
        await _scheduler_task


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service=APP_NAME, timestamp_utc=datetime.now(timezone.utc))


@app.get("/latest-conditions", response_model=LatestConditionsResponse)
def latest_conditions(
    latitude: float | None = None,
    longitude: float | None = None,
    timezone_name: str = "Europe/London",
) -> LatestConditionsResponse:
    try:
        if latitude is not None and longitude is not None:
            payload = get_live_conditions(latitude=latitude, longitude=longitude, timezone_name=timezone_name)
        else:
            payload = get_latest_conditions()
    except DataNotReadyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return LatestConditionsResponse(**payload)


@app.get("/forecast", response_model=ForecastResponse)
def forecast(
    latitude: float | None = None,
    longitude: float | None = None,
    timezone_name: str = "Europe/London",
) -> ForecastResponse:
    try:
        if latitude is not None and longitude is not None:
            payload = get_live_forecast(latitude=latitude, longitude=longitude, timezone_name=timezone_name)
        else:
            payload = get_latest_forecast()
    except DataNotReadyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ForecastResponse(**payload)


@app.post("/estimate-risk", response_model=RiskResponse)
def estimate_risk_endpoint(request: RiskRequest) -> RiskResponse:
    result = estimate_risk(
        uv_index=request.uv_index,
        skin_type=request.skin_type,
        exposure_fraction=request.exposure_fraction,
        spf=request.spf,
    )
    return RiskResponse(
        uv_index=request.uv_index,
        skin_type=request.skin_type,
        exposure_fraction=request.exposure_fraction,
        spf=request.spf,
        risk_level=result.risk_level,
        time_to_burn_minutes=result.time_to_burn_minutes,
        time_to_burn_spf_minutes=result.time_to_burn_spf_minutes,
        vitd_rate_iu_per_hour=result.vitd_rate_iu_per_hour,
        vitd_rate_spf_iu_per_hour=result.vitd_rate_spf_iu_per_hour,
        safe_window_minutes=result.safe_window_minutes,
        vitd_in_safe_window_iu=result.vitd_in_safe_window_iu,
        recommendation=result.recommendation,
        disclaimer=DISCLAIMER,
    )


@app.put("/profiles/{user_id}", response_model=UserProfileResponse)
def upsert_profile(user_id: str, request: UserProfileUpsertRequest) -> UserProfileResponse:
    payload = request.model_dump()
    payload["user_id"] = user_id
    record = upsert_user_profile(payload)
    return UserProfileResponse(**record)


@app.get("/profiles/{user_id}", response_model=UserProfileResponse)
def get_profile(user_id: str) -> UserProfileResponse:
    record = get_user_profile(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Profile not found for user_id={user_id}")
    return UserProfileResponse(**record)


@app.get("/historical-daily", response_model=list[DailyWeatherRow])
def historical_daily(
    limit: int = 14,
    latitude: float | None = None,
    longitude: float | None = None,
    timezone_name: str = "Europe/London",
) -> list[DailyWeatherRow]:
    if latitude is not None and longitude is not None:
        rows = get_live_historical_daily(
            latitude=latitude,
            longitude=longitude,
            timezone_name=timezone_name,
            limit=limit,
        )
    else:
        rows = get_historical_daily(limit=limit)
    return [DailyWeatherRow(**r) for r in rows]


@app.get("/hourly-timeline", response_model=HourlyTimelineResponse)
def hourly_timeline(
    latitude: float = 51.5072,
    longitude: float = -0.1276,
    timezone_name: str = "Europe/London",
) -> HourlyTimelineResponse:
    try:
        payload = get_hourly_timeline(latitude=latitude, longitude=longitude, timezone_name=timezone_name)
    except DataNotReadyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return HourlyTimelineResponse(**payload)


@app.get("/wearable-sensor-feed", response_model=WearableSensorFeedResponse)
def wearable_sensor_feed(limit: int = 24) -> WearableSensorFeedResponse:
    try:
        payload = get_wearable_sensor_feed(limit=limit)
    except DataNotReadyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return WearableSensorFeedResponse(**payload)


@app.post("/notifications/run-now", response_model=NotificationRunResponse)
def run_notifications_now() -> NotificationRunResponse:
    result = evaluate_daily_notifications()
    decisions = [NotificationDecision(**row) for row in result["decisions"]]
    return NotificationRunResponse(
        run_at_utc=result["run_at_utc"],
        total_profiles=result["total_profiles"],
        decisions=decisions,
    )


@app.post("/profiles/{user_id}/exposure-events", response_model=ExposureEventResponse)
def create_exposure_event(user_id: str, request: ExposureEventCreateRequest) -> ExposureEventResponse:
    if get_user_profile(user_id) is None:
        raise HTTPException(status_code=404, detail=f"Profile not found for user_id={user_id}")

    event = insert_exposure_event(
        {
            "user_id": user_id,
            "event_time_utc": request.event_time_utc,
            "minutes_outdoors": request.minutes_outdoors,
            "sunscreen_spf": request.sunscreen_spf,
            "notes": request.notes,
        }
    )
    return ExposureEventResponse(**event)


@app.get("/profiles/{user_id}/exposure-events", response_model=list[ExposureEventResponse])
def get_exposure_events(user_id: str, limit: int = 200) -> list[ExposureEventResponse]:
    if get_user_profile(user_id) is None:
        raise HTTPException(status_code=404, detail=f"Profile not found for user_id={user_id}")

    rows = list_exposure_events(user_id=user_id, limit=limit)
    return [ExposureEventResponse(**row) for row in rows]
