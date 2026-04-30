# Sunburn and Vitamin D Backend

FastAPI backend that reads forecast/weather CSV artifacts, computes personalized risk, stores user preferences, and evaluates 6 AM high-risk push notification decisions.

This backend supports two distinct time-series sources for coursework evidence:
- Environmental series from public APIs (via your logged weather/UV CSVs)
- User-generated exposure-event series collected through the app

## Features
- `GET /health` service check
- `GET /latest-conditions` latest observed hourly conditions
- `GET /forecast` latest `t+1` forecast from model output CSV
- `POST /estimate-risk` sunburn + vitamin D estimate
- `PUT /profiles/{user_id}` upsert user profile (including timezone + push subscription payload)
- `GET /profiles/{user_id}` fetch profile
- `POST /profiles/{user_id}/exposure-events` log user outdoor exposure events (second time-series)
- `GET /profiles/{user_id}/exposure-events` read user exposure event history
- `POST /notifications/run-now` evaluate notification decisions immediately
- Background scheduler polls every minute and evaluates profiles due at local 06:00

## Install
```bash
cd backend
pip install -r requirements.txt
```

## Run
```bash
cd backend
uvicorn app.main:app --reload
```

API docs:
- Swagger: `http://127.0.0.1:8000/docs`

## Notes
- Actual push delivery is intentionally not integrated yet (this will be wired when moving to APK).
- For now, notification decisions are stored in SQLite at `backend/data/sunburn_app.db`.
- The scheduler uses each profile timezone and triggers at local 06:00.
