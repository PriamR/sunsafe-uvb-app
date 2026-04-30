from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.config import (
    DAILY_LOG_CSV,
    DEFAULT_LATITUDE,
    DEFAULT_LOCATION_NAME,
    DEFAULT_LONGITUDE,
    FORECAST_CSV,
    HOURLY_LOG_CSV,
    WEARABLE_SENSOR_CSV,
)


class DataNotReadyError(RuntimeError):
    pass


def _read_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _format_hour_label(timestamp_text: str) -> str:
    hour = datetime.fromisoformat(timestamp_text).hour
    suffix = "AM" if hour < 12 else "PM"
    hour_12 = hour % 12 or 12
    return f"{hour_12}{suffix}"


def _load_json(url: str) -> dict:
    with urlopen(url, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def resolve_location_name(latitude: float, longitude: float) -> str:
    query = urlencode({"lat": latitude, "lon": longitude, "format": "jsonv2"})
    url = f"https://nominatim.openstreetmap.org/reverse?{query}"
    try:
        request = Request(url, headers={"User-Agent": "SunSafeApp/1.0"})
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return f"{latitude:.2f}, {longitude:.2f}"

    address = payload.get("address") or {}
    if not address:
        return f"{latitude:.2f}, {longitude:.2f}"

    locality = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("hamlet")
        or address.get("county")
        or payload.get("name")
        or ""
    )
    admin = address.get("state") or address.get("country") or ""
    if locality and admin and locality != admin:
        return f"{locality}, {admin}"
    return locality or admin or f"{latitude:.2f}, {longitude:.2f}"


def _average_cloud_by_date(times: list[str], clouds: list[float]) -> dict[str, float]:
    cloud_by_date: dict[str, list[float]] = {}
    for ts, cloud in zip(times, clouds):
        date_key = str(ts)[:10]
        cloud_by_date.setdefault(date_key, []).append(float(cloud or 0.0))
    return {date_key: round(sum(values) / len(values), 1) for date_key, values in cloud_by_date.items() if values}


def get_latest_forecast() -> dict:
    rows = _read_csv_rows(FORECAST_CSV)
    if not rows:
        raise DataNotReadyError(f"Forecast data not found at {FORECAST_CSV}")

    row = rows[-1]
    return {
        "generated_at": row.get("generated_at", datetime.now(timezone.utc).isoformat()),
        "base_date": row.get("base_date", ""),
        "target_date": row.get("target_date", ""),
        "horizon": row.get("horizon", "t+1"),
        "pred_uv_mean": float(row.get("pred_uv_mean") or 0.0),
        "pred_uv_std": float(row.get("pred_uv_std") or 0.0),
        "pred_cloud_mean": float(row.get("pred_cloud_mean") or 0.0),
        "pred_cloud_std": float(row.get("pred_cloud_std") or 0.0),
    }


def get_latest_conditions() -> dict:
    rows = _read_csv_rows(HOURLY_LOG_CSV)
    if not rows:
        raise DataNotReadyError(f"Hourly weather log not found at {HOURLY_LOG_CSV}")

    row = rows[-1]
    return {
        "location_name": row.get("location_name") or DEFAULT_LOCATION_NAME,
        "timestamp": row.get("timestamp") or "",
        "uv_index": float(row.get("uv_index") or 0.0),
        "temperature_2m": float(row.get("temperature_2m") or 0.0),
        "relative_humidity_2m": float(row.get("relative_humidity_2m") or 0.0),
        "cloud_cover": float(row.get("cloud_cover") or 0.0),
    }


def get_live_conditions(
    latitude: float = DEFAULT_LATITUDE,
    longitude: float = DEFAULT_LONGITUDE,
    timezone_name: str = "Europe/London",
) -> dict:
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "uv_index,temperature_2m,relative_humidity_2m,cloud_cover",
            "forecast_days": 1,
            "timezone": timezone_name,
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{query}"

    payload = _load_json(url)

    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    uv_values = hourly.get("uv_index") or []
    temperatures = hourly.get("temperature_2m") or []
    humidities = hourly.get("relative_humidity_2m") or []
    clouds = hourly.get("cloud_cover") or []
    if not times:
        raise DataNotReadyError("Live conditions unavailable from Open-Meteo")

    current_hour = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    current_key = current_hour.isoformat(timespec="minutes")[:16]

    selected_index = 0
    for idx, ts in enumerate(times):
        if str(ts) == current_key:
            selected_index = idx
            break
        if str(ts) > current_key:
            selected_index = max(0, idx - 1)
            break
        selected_index = idx

    return {
        "location_name": resolve_location_name(latitude, longitude),
        "timestamp": str(times[selected_index]),
        "uv_index": float(uv_values[selected_index] or 0.0),
        "temperature_2m": float(temperatures[selected_index] or 0.0),
        "relative_humidity_2m": float(humidities[selected_index] or 0.0),
        "cloud_cover": float(clouds[selected_index] or 0.0),
    }


def get_historical_daily(limit: int = 14) -> list[dict]:
    """Return recent daily weather rows with per-day cloud cover from hourly data."""
    daily_rows = _read_csv_rows(DAILY_LOG_CSV)
    hourly_rows = _read_csv_rows(HOURLY_LOG_CSV)

    cloud_by_date: dict[str, list[float]] = {}
    for hr in hourly_rows:
        ts = hr.get("timestamp", "")
        d = ts[:10] if len(ts) >= 10 else ""
        if d:
            cloud_by_date.setdefault(d, []).append(float(hr.get("cloud_cover") or 0.0))

    recent = daily_rows[-limit:] if len(daily_rows) > limit else daily_rows
    result = []
    for row in recent:
        d = row.get("date", "")
        clouds = cloud_by_date.get(d, [])
        avg_cloud = sum(clouds) / len(clouds) if clouds else 0.0
        result.append({
            "date": d,
            "uv_index_max": float(row.get("uv_index_max") or 0.0),
            "temperature_2m_max": float(row.get("temperature_2m_max") or 0.0),
            "temperature_2m_min": float(row.get("temperature_2m_min") or 0.0),
            "cloud_cover_mean": round(avg_cloud, 1),
            "sunrise": row.get("sunrise", ""),
            "sunset": row.get("sunset", ""),
        })
    return result


def get_hourly_timeline(
    latitude: float = DEFAULT_LATITUDE,
    longitude: float = DEFAULT_LONGITUDE,
    timezone_name: str = "Europe/London",
) -> dict:
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "uv_index,temperature_2m,cloud_cover",
            "forecast_days": 2,
            "timezone": timezone_name,
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{query}"

    payload = _load_json(url)

    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    uv_values = hourly.get("uv_index") or []
    temperatures = hourly.get("temperature_2m") or []
    clouds = hourly.get("cloud_cover") or []
    if not times:
        raise DataNotReadyError("Hourly timeline unavailable from Open-Meteo")

    today_str = datetime.now().astimezone().date().isoformat()
    points: list[dict] = []
    for ts, uv, temp, cloud in zip(times, uv_values, temperatures, clouds):
        if not str(ts).startswith(today_str):
            continue

        hour_label = _format_hour_label(str(ts))
        points.append(
            {
                "timestamp": str(ts),
                "local_hour_label": hour_label,
                "uv_index": float(uv or 0.0),
                "temperature_2m": float(temp or 0.0),
                "cloud_cover": float(cloud or 0.0),
            }
        )

    if not points:
        fallback_date = str(times[0])[:10]
        for ts, uv, temp, cloud in zip(times, uv_values, temperatures, clouds):
            if not str(ts).startswith(fallback_date):
                continue
            hour_label = _format_hour_label(str(ts))
            points.append(
                {
                    "timestamp": str(ts),
                    "local_hour_label": hour_label,
                    "uv_index": float(uv or 0.0),
                    "temperature_2m": float(temp or 0.0),
                    "cloud_cover": float(cloud or 0.0),
                }
            )
        today_str = fallback_date

    return {
        "location_name": resolve_location_name(latitude, longitude),
        "source": "open-meteo-forecast",
        "timezone": payload.get("timezone") or timezone_name,
        "date": today_str,
        "points": points,
    }


def get_live_forecast(
    latitude: float = DEFAULT_LATITUDE,
    longitude: float = DEFAULT_LONGITUDE,
    timezone_name: str = "Europe/London",
) -> dict:
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "uv_index_max,temperature_2m_max,temperature_2m_min,sunrise,sunset",
            "hourly": "cloud_cover",
            "forecast_days": 3,
            "timezone": timezone_name,
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{query}"
    payload = _load_json(url)

    daily = payload.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise DataNotReadyError("Forecast unavailable from Open-Meteo")

    target_index = 1 if len(dates) > 1 else 0
    target_date = str(dates[target_index])
    cloud_mean = _average_cloud_by_date(payload.get("hourly", {}).get("time") or [], payload.get("hourly", {}).get("cloud_cover") or []).get(target_date, 0.0)
    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "location_name": resolve_location_name(latitude, longitude),
        "source": "open-meteo-daily-forecast",
        "generated_at": generated_at,
        "base_date": str(dates[0]),
        "target_date": target_date,
        "horizon": "t+1",
        "pred_uv_mean": float((daily.get("uv_index_max") or [0.0])[target_index] or 0.0),
        "pred_uv_std": 0.0,
        "pred_cloud_mean": float(cloud_mean),
        "pred_cloud_std": 0.0,
    }


def get_live_historical_daily(
    latitude: float = DEFAULT_LATITUDE,
    longitude: float = DEFAULT_LONGITUDE,
    timezone_name: str = "Europe/London",
    limit: int = 14,
) -> list[dict]:
    safe_limit = max(1, min(limit, 31))
    end_date = datetime.now().date()
    start_date = end_date - timedelta(days=safe_limit - 1)
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "daily": "uv_index_max,temperature_2m_max,temperature_2m_min,sunrise,sunset",
            "hourly": "cloud_cover",
            "timezone": timezone_name,
        }
    )
    url = f"https://archive-api.open-meteo.com/v1/archive?{query}"
    payload = _load_json(url)

    daily = payload.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise DataNotReadyError("Historical daily data unavailable from Open-Meteo")

    cloud_mean = _average_cloud_by_date(payload.get("hourly", {}).get("time") or [], payload.get("hourly", {}).get("cloud_cover") or [])
    rows: list[dict] = []
    uv_values = daily.get("uv_index_max") or []
    max_temps = daily.get("temperature_2m_max") or []
    min_temps = daily.get("temperature_2m_min") or []
    sunrises = daily.get("sunrise") or []
    sunsets = daily.get("sunset") or []
    for idx, date_key in enumerate(dates):
        rows.append(
            {
                "date": str(date_key),
                "uv_index_max": float(uv_values[idx] or 0.0),
                "temperature_2m_max": float(max_temps[idx] or 0.0),
                "temperature_2m_min": float(min_temps[idx] or 0.0),
                "cloud_cover_mean": float(cloud_mean.get(str(date_key), 0.0)),
                "sunrise": str((sunrises[idx] if idx < len(sunrises) else "") or ""),
                "sunset": str((sunsets[idx] if idx < len(sunsets) else "") or ""),
            }
        )
    return rows


def get_wearable_sensor_feed(limit: int = 24) -> dict:
    rows = _read_csv_rows(WEARABLE_SENSOR_CSV)
    if not rows:
        raise DataNotReadyError(f"Wearable sensor CSV not found or empty at {WEARABLE_SENSOR_CSV}")

    safe_limit = max(1, min(limit, 10000))
    recent_rows = rows[-safe_limit:]
    parsed_rows: list[dict] = []
    for row in recent_rows:
        parsed_rows.append(
            {
                "timestamp_utc": row.get("timestamp_utc") or row.get("timestamp") or "",
                "sensor_id": row.get("sensor_id") or row.get("device_id") or "wearable-uv-01",
                "uv_index": float(row.get("uv_index") or 0.0),
                "device_temperature_c": float(row.get("device_temperature_c")) if row.get("device_temperature_c") not in (None, "") else None,
                "relative_humidity_pct": float(row.get("relative_humidity_pct")) if row.get("relative_humidity_pct") not in (None, "") else None,
                "sensor_status": row.get("sensor_status") or "ok",
                "notes": row.get("notes") or "",
            }
        )

    latest = parsed_rows[-1]
    return {
        "source_file": str(WEARABLE_SENSOR_CSV.name),
        "sensor_id": latest["sensor_id"],
        "latest_timestamp_utc": latest["timestamp_utc"],
        "latest_uv_index": latest["uv_index"],
        "row_count": len(parsed_rows),
        "rows": parsed_rows,
    }
