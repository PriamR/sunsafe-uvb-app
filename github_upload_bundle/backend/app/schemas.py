from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    timestamp_utc: datetime


class RiskRequest(BaseModel):
    uv_index: float = Field(..., ge=0)
    skin_type: int = Field(..., ge=1, le=6)
    exposure_fraction: float = Field(..., ge=0.0, le=1.0)
    spf: int = Field(default=0, ge=0, le=100)


class RiskResponse(BaseModel):
    uv_index: float
    skin_type: int
    exposure_fraction: float
    spf: int
    risk_level: str
    time_to_burn_minutes: float
    time_to_burn_spf_minutes: float
    vitd_rate_iu_per_hour: float
    vitd_rate_spf_iu_per_hour: float
    safe_window_minutes: float
    vitd_in_safe_window_iu: float
    recommendation: str
    disclaimer: str


class ForecastResponse(BaseModel):
    location_name: str = ""
    source: str = ""
    generated_at: str
    base_date: str
    target_date: str
    horizon: str
    pred_uv_mean: float
    pred_uv_std: float
    pred_cloud_mean: float
    pred_cloud_std: float


class LatestConditionsResponse(BaseModel):
    location_name: str
    timestamp: str
    uv_index: float
    temperature_2m: float
    relative_humidity_2m: float
    cloud_cover: float


class UserProfileUpsertRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=64)
    timezone: str = Field(default="Europe/London", min_length=1, max_length=64)
    skin_type: int = Field(..., ge=1, le=6)
    exposure_fraction: float = Field(..., ge=0.0, le=1.0)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    push_subscription_json: str = Field(default="")
    high_risk_threshold_minutes: float = Field(default=30.0, gt=0.0)


class UserProfileResponse(BaseModel):
    user_id: str
    timezone: str
    skin_type: int
    exposure_fraction: float
    latitude: float
    longitude: float
    high_risk_threshold_minutes: float
    created_at: str
    updated_at: str


class NotificationDecision(BaseModel):
    user_id: str
    target_date: str
    predicted_uv: float
    risk_level: str
    time_to_burn_minutes: float
    should_send: bool
    reason: str


class NotificationRunResponse(BaseModel):
    run_at_utc: str
    total_profiles: int
    decisions: list[NotificationDecision]


class DailyWeatherRow(BaseModel):
    date: str
    uv_index_max: float
    temperature_2m_max: float
    temperature_2m_min: float
    cloud_cover_mean: float
    sunrise: str
    sunset: str


class HourlyTimelinePoint(BaseModel):
    timestamp: str
    local_hour_label: str
    uv_index: float
    temperature_2m: float
    cloud_cover: float


class HourlyTimelineResponse(BaseModel):
    location_name: str
    source: str = ""
    timezone: str
    date: str
    points: list[HourlyTimelinePoint]


class WearableSensorRow(BaseModel):
    timestamp_utc: str
    sensor_id: str
    uv_index: float
    device_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    sensor_status: str = ""
    notes: str = ""


class WearableSensorFeedResponse(BaseModel):
    source_file: str
    sensor_id: str
    latest_timestamp_utc: str
    latest_uv_index: float
    row_count: int
    rows: list[WearableSensorRow]


class ExposureEventCreateRequest(BaseModel):
    event_time_utc: str = Field(..., min_length=10, max_length=64)
    minutes_outdoors: float = Field(..., ge=0.0, le=1440.0)
    sunscreen_spf: int = Field(default=0, ge=0, le=100)
    notes: str = Field(default="", max_length=280)


class ExposureEventResponse(BaseModel):
    id: int
    user_id: str
    event_time_utc: str
    minutes_outdoors: float
    sunscreen_spf: int
    notes: str
    created_at: str
