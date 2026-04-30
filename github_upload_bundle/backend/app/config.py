from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = DATA_DIR / "logs"
BACKEND_DIR = PROJECT_ROOT / "backend"
DB_DIR = BACKEND_DIR / "data"
DB_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DB_DIR / "sunburn_app.db"

FORECAST_CSV = LOG_DIR / "forecast_uv_cloud_mc_dropout.csv"
HOURLY_LOG_CSV = LOG_DIR / "hourly_weather_uv_log.csv"
DAILY_LOG_CSV = LOG_DIR / "daily_weather_uv_log.csv"
WEARABLE_SENSOR_CSV = LOG_DIR / "wearable_uv_sensor_feed.csv"

DEFAULT_LOCATION_NAME = "London"
DEFAULT_LATITUDE = 51.5072
DEFAULT_LONGITUDE = -0.1276
