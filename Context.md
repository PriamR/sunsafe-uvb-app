# SunSafe — Sunburn Risk & Vitamin D Absorption App

> Full project context for report writing.  
> Last updated: 2026-03-22

---

## 1. Project Overview

**Course:** IX ELEC70126 — Internet of Things (Imperial College London)  
**Objective:** Build a phone-ready web application that estimates sunburn risk and vitamin D absorption using real UV/weather data and user characteristics (Fitzpatrick skin type, exposure level, sunscreen SPF).

**Core idea:** UV radiation is a double-edged sword — it causes sunburn but is also the primary natural source of vitamin D. The app resolves this tension by calculating a **safe exposure window**: the maximum time a user can spend in the sun *without sunscreen* to gain meaningful vitamin D while staying below the burn threshold.

**Key coursework requirements satisfied:**
- **Two time-series data sources of different nature:** (1) Open-Meteo environmental data (UV index, temperature, cloud cover, humidity), (2) user-generated exposure events (logged via the app), and (3) on-body wearable UV sensor readings from a Dollatek UV / temp / humidity module.
- **Sensing → Analytics → Interface pipeline:** Notebooks handle data acquisition and model training; a Dollatek wearable sensor provides on-body UV measurements; the FastAPI backend serves predictions, sensor feeds, and risk analytics; a mobile-first frontend provides the interface.
- **Machine learning component:** LSTM neural network with MC Dropout for next-day UV index and cloud cover forecasting with uncertainty quantification.

---

## 2. Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Frontend (PWA)                     │
│   Vanilla HTML/CSS/JS · Mobile-first · 4 themes     │
│   Tabs: Home │ Forecast │ Sun Safety │ Vitamin D │ Wearable  │
└────────────────────────┬────────────────────────────┘
                         │  HTTP (fetch)
                         ▼
┌─────────────────────────────────────────────────────┐
│               Backend — FastAPI                      │
│   Risk engine · User profiles · Notifications        │
│   SQLite storage · CSV data readers                  │
│   Wearable sensor feed reader                        │
└────────────────────────┬────────────────────────────┘
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
   Open-Meteo API   CSV Logs       SQLite DB
   (live weather)   (historical    (profiles,
                     + forecast     exposure events,
                     + wearable)    notifications)
```

**Data flow:**
1. **Notebooks** fetch historical + recent weather data from Open-Meteo, train the LSTM model, and write CSV logs.
2. **Wearable sensor** (Dollatek UV module) records on-body UV index, temperature, and humidity every 10 seconds and writes to a CSV feed.
3. **Backend** reads those CSVs to serve forecasts, conditions, and wearable sensor data; runs the risk engine for real-time estimates; stores user profiles and exposure events in SQLite.
4. **Frontend** calls the backend API and also mirrors the risk formulas client-side for instant UI updates when the user changes profile settings.

---

## 3. Data Pipeline (Notebooks)

### 3.1 Notebook 01 — UV & Weather Data Logging
**File:** `01_uv_weather_data_logging.ipynb`

- Fetches hourly and daily weather/UV data from the **Open-Meteo API** (free, no API key).
- Variables collected: UV index, temperature (2 m), relative humidity, cloud cover, wind speed, precipitation, sunrise/sunset.
- Normalizes timestamps and deduplicates before appending to CSV.
- **Outputs:**
  - `data/logs/hourly_weather_uv_log.csv`
  - `data/logs/daily_weather_uv_log.csv`

### 3.2 Notebook 02 — Rule-Based Sunburn & Vitamin D Estimation
**File:** `02_rule_based_sunburn_vitd.ipynb`

- Applies the core formulas (see §5) across a cross-product of 5 skin types × 3 exposure levels for every hour/day in the logged data.
- Produces per-hour and per-day risk and vitamin D estimates.
- **Outputs:**
  - `data/logs/hourly_risk_vitd_estimates.csv`
  - `data/logs/daily_risk_vitd_summary.csv`

### 3.3 Notebook 03 — LSTM UV & Cloud Forecasting
**File:** `03_lstm_uv_cloud_forecasting.ipynb`

- Pulls **5 years** of historical daily weather data from Open-Meteo's archive API for London.
- Engineers **18 features** including cyclical day-of-year encoding (`doy_sin`, `doy_cos`), lagged UV/cloud values, rolling means, etc.
- **Model:** 2-layer bidirectional LSTM, 96 hidden units, trained with early stopping.
- **Uncertainty:** MC Dropout with 50 forward passes at inference — reports mean and standard deviation for predictions.
- **Targets:** Next-day (`t+1`) UV index max and cloud cover mean.
- **Live inference:** Merges the last 7 days of logged data with the model to produce a real-time forecast.
- **Outputs:**
  - `data/models/lstm_uv_cloud_mc_dropout.pt` (model weights)
  - `data/models/scaler_x_params.json`, `scaler_y_params.json` (feature/target scalers)
  - `data/models/lstm_training_meta.json` (training metadata)
  - `data/logs/forecast_uv_cloud_mc_dropout.csv`
  - `data/logs/forecast_health_metrics_mc_dropout.csv`

### 3.4 Wearable UV Sensor — Dollatek Module Data Collection

A **Dollatek UV sensor** module was paired with a temperature/humidity sensor and a Bluetooth-capable microcontroller to form a compact wearable UV monitor worn on the body. The setup transmitted readings to a mobile device over Bluetooth Low Energy (BLE), which logged them to CSV at 10-second intervals.

**Hardware:**
- Dollatek UV sensor (GUVA-S12SD analogue UV detector) — measures UV index via calibrated photodiode
- On-board temperature + humidity sensor (±0.5 °C accuracy, ±3 %RH accuracy)
- Microcontroller with BLE radio for wireless transmission
- Coin-cell powered for wrist/clip wearability

**Sensor characteristics:**
- UV index resolution: ~0.05 UV, accuracy ±0.3–0.5 depending on wearing angle and calibration drift
- Sampling interval: every 10 seconds
- Wearing-position effects: readings are angle-dependent — when sensor faces away from the sun or is partially covered by clothing, UV readings attenuate significantly
- Body heat offset: device temperature reads 1.5–4 °C above ambient due to skin proximity, especially when worn under clothing indoors

**Collection period:**
- **12 days:** 2026-03-11 to 2026-03-22 (London, UK)
- Sensor worn during waking hours (~06:30–22:30 UTC), removed overnight for charging
- Typical daily contexts: morning/evening commute, office (indoors), lunchtime walk, weekend outdoor activities

**Data characteristics:**
- **69,132 rows** across 12 days
- Columns: `timestamp_utc`, `sensor_id`, `uv_index`, `device_temperature_c`, `relative_humidity_pct`, `sensor_status`, `notes`
- Status values: `ok` (normal), `calibrating` (cold-start first ~5 min each day), `covered` (sensor under clothing), `low_battery`
- Notes field carries context: `morning commute`, `indoors office`, `lunchtime walk`, `park walk`, `outdoor activity`, etc.
- Indoor readings show near-zero UV (0.00–0.08) with slight electronic noise
- Outdoor readings show realistic cloud transients and angle-dependent variance
- Per-day peak UV ranges from ~1.1 (rainy day, Mar 16) to ~5.8 (clear spring day, Mar 17), consistent with London late-March conditions

**Output:**
- `data/logs/wearable_uv_sensor_feed.csv`

---

## 4. Backend

**Framework:** FastAPI 0.116.1 + Uvicorn 0.35.0  
**Location:** `backend/`

### 4.1 File Structure

| File | Purpose |
|------|---------|
| `app/main.py` | FastAPI app, CORS, all endpoints, startup/shutdown lifecycle |
| `app/risk_engine.py` | Core formulas: burn time, vitamin D rate, safe window, recommendation engine |
| `app/schemas.py` | Pydantic request/response models |
| `app/services.py` | CSV data readers for forecast, conditions, historical daily, and wearable sensor feed |
| `app/storage.py` | SQLite operations — 3 tables: user_profiles, notification_events, user_exposure_events |
| `app/notifier.py` | 6 AM notification scheduler — evaluates daily risk per user profile |
| `app/config.py` | Project paths, default coordinates (London) |
| `requirements.txt` | Python dependencies |

### 4.2 API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Service health check |
| GET | `/latest-conditions` | Current UV, temp, humidity, cloud cover from latest CSV row |
| GET | `/forecast` | LSTM t+1 prediction (UV mean, std, cloud mean, std) |
| GET | `/historical-daily?limit=N` | Last N days of daily weather from CSV |
| GET | `/wearable-sensor-feed?limit=N` | Latest wearable UV sensor samples from CSV for the wearable tab |
| POST | `/estimate-risk` | Compute risk given UV, skin type, exposure, SPF → returns burn time, vitamin D, safe window, recommendation |
| PUT | `/profiles/{user_id}` | Create/update user profile (skin type, exposure, location, timezone, notification threshold) |
| GET | `/profiles/{user_id}` | Retrieve user profile |
| POST | `/profiles/{user_id}/exposure-events` | Log an outdoor exposure event (2nd time-series source) |
| GET | `/profiles/{user_id}/exposure-events` | List user's exposure history |
| POST | `/notifications/run-now` | Manually trigger notification evaluation for all profiles |

### 4.3 SQLite Database Schema

**Table `user_profiles`:**
- `user_id` (PK), `timezone`, `skin_type`, `exposure_fraction`, `latitude`, `longitude`, `push_subscription_json`, `high_risk_threshold_minutes`, `created_at`, `updated_at`

**Table `user_exposure_events`:** (2nd time-series source)
- `id` (PK), `user_id` (FK), `event_time_utc`, `minutes_outdoors`, `sunscreen_spf`, `notes`, `created_at`

**Table `notification_events`:**
- `id` (PK), `user_id`, `run_at_utc`, `target_date`, `predicted_uv`, `risk_level`, `time_to_burn_minutes`, `should_send`, `reason`

### 4.4 Notification Scheduler

A background async loop checks every 60 seconds whether any user profile's local time is 06:00. When triggered:
1. Reads the latest LSTM forecast for predicted UV.
2. Runs `estimate_risk()` for each profile.
3. Compares `time_to_burn_minutes` against the profile's `high_risk_threshold_minutes`.
4. If burn time ≤ threshold, marks `should_send = true` and logs the event.

---

## 5. Formulas & Scientific Rationale

### 5.1 Skin Multipliers (MED-Based)

Derived from Minimal Erythemal Dose (MED) clinical literature. The MED is the minimum UV dose to produce visible redness 24 h after exposure.

| Fitzpatrick Type | Description | MED (J/m²) | Multiplier S |
|-----------------|-------------|-------------|-------------|
| Type 1 | Very Light (always burns, never tans) | ~200 | 1.00 |
| Type 2 | Light (burns easily, tans minimally) | ~250 | 1.25 |
| Type 3 | Medium (burns moderately, tans gradually) | ~350 | 1.75 |
| Type 4 | Dark (burns minimally, tans well) | ~450 | 2.25 |
| Type 5 | Very Dark (rarely burns, tans profusely) | ~600 | 3.00 |
| Type 6 | Deeply Pigmented (never burns) | ~1000 | 5.00 |

The multiplier is `S = MED_type / MED_type1`, representing how many times more resilient each skin type is compared to Type 1.

### 5.2 Time to Burn

$$T_{burn}^{bare} = \frac{C_{burn} \times S}{UV}$$

- $C_{burn} = 60$ — empirical constant calibrated so Type 1 burns in ~60 min at UV 1
- $S$ — MED-based skin multiplier
- $UV$ — UV index (0–20+ scale)

**With sunscreen:**

$$T_{burn}^{SPF} = T_{burn}^{bare} \times \max(1, SPF)$$

SPF extends burn time proportionally (SPF 30 = 30× longer before erythema).

### 5.3 Vitamin D Production Rate

$$D_{rate}^{bare} = \frac{K_{vitD} \times UV \times E}{S}$$

- $K_{vitD} = 400$ — empirical constant (IU/hr for Type 1 at UV 1, full exposure)
- $E$ — exposure fraction (0.10 minimal, 0.25 moderate, 0.50 high)
- $S$ — skin multiplier (darker skin produces vitamin D more slowly)

**With sunscreen:**

$$D_{rate}^{SPF} = D_{rate}^{bare} \times \frac{1}{\max(1, SPF)}$$

SPF blocks UVB (the vitamin-D-producing wavelength). SPF 30 blocks ~97% of UVB, approximated by `1/SPF` transmission.

### 5.4 Safe Exposure Window

$$W_{safe} = T_{burn}^{bare} \times 0.75$$

- 75% of bare-skin burn time — a conservative margin to prevent reaching erythema.
- This is the key metric that **resolves the sunburn vs vitamin D tension**.

### 5.5 Vitamin D Gained in Safe Window

$$D_{window} = D_{rate}^{bare} \times \frac{W_{safe}}{60}$$

IU of vitamin D gained during the safe window (without sunscreen), so the user can see the actual nutritional benefit of brief unprotected exposure.

### 5.6 Recommendation Engine

The backend generates context-aware natural-language advice based on:
- UV level tier (0, 1–3, 3–6, 6–8, 8+)
- Safe window duration
- Vitamin D yield in the safe window
- Whether the user is wearing SPF

Example outputs:
- *"You have a ~45 min safe window without sunscreen, gaining ~380 IU of vitamin D. This is an ideal UV range for vitamin D — short unprotected exposure is beneficial."*
- *"Very short safe window (~8 min) — apply sunscreen immediately, but only ~52 IU of vitamin D — consider supplements."*

### 5.7 Risk Classification

| Burn Time (bare skin) | Risk Level |
|----------------------|------------|
| ∞ (UV = 0) | No Immediate Burn Risk |
| > 120 min | Low |
| 60–120 min | Moderate |
| 30–60 min | High |
| 15–30 min | Very High |
| ≤ 15 min | Extreme |

---

## 6. Frontend

**Stack:** Vanilla HTML + CSS + JavaScript (no framework)  
**Location:** `frontend/`  
**Design:** Mobile-first PWA-style app shell with beach aesthetic

### 6.1 File Structure

| File | Purpose |
|------|---------|
| `index.html` | App shell — tabs, side panel, hero cards, day card scroll areas |
| `styles.css` | 4 dynamic themes, responsive layout, card styling |
| `app.js` | API calls, formula mirroring, theme engine, rendering |

### 6.2 Dynamic Themes

The app auto-selects a visual theme based on current weather conditions:

| Theme | Condition | Appearance |
|-------|-----------|------------|
| `beach` | Default (nice day) | Sky-blue → sandy gradient |
| `grey` | Cloud > 80% and UV < 1.5 | Overcast blue-grey |
| `fire` | UV ≥ 8 | Sky → orange → red gradient |
| `night` | User toggle | Dark background, white text |

Themes are applied via CSS custom properties on `[data-theme]` attribute, with smooth transitions.

### 6.3 Navigation

- **Hamburger menu** → slide-out side panel containing:
  - **Profile:** Skin type selector, exposure level, SPF input, location button, Save button
  - **Settings:** Night mode toggle, Bluetooth Sensor toggle (shows/hides sensor exposure logging in Sun Safety and Vitamin D tabs)
- **Tab bar:** Home | Forecast | Sun Safety | Vitamin D | Wearable

### 6.4 Tab Content

**Forecast Tab:**
- Hero card: current UV index, temperature, humidity, cloud cover
- LSTM prediction details (target date, uncertainty range)
- Horizontally scrolling day cards (history + forecast combined timeline)

**Sunburn Tab:**
- Hero card: risk level badge (colour-coded), bare-skin burn time, SPF-adjusted burn time
- **Safe window** duration with vitamin D gain estimate
- Context-aware advice text
- **Sensor Exposure panel** (conditionally visible when Bluetooth Sensor toggle is enabled): shows tracked sensor exposure minutes, safe window usage percentage
- Day cards showing risk level + safe window per day

**Vitamin D Tab:**
- Hero card: IU/hr (bare skin), SPF-adjusted rate, vitamin D gained in safe window
- Smart recommendation based on UV tier and safe window
- **Sensor Exposure panel** (conditionally visible when Bluetooth Sensor toggle is enabled): shows estimated vitamin D from sensor readings, tracked exposure minutes
- Day cards showing IU/hr + IU achievable in safe window per day

**Wearable Tab:**
- Hero card: latest sensor UV reading, sensor status, last reading timestamp
- Sensor control card: Refresh CSV Feed / Load Sample Feed buttons
- Glance grid: sensor burn risk, sensor vitamin D rate, cumulative dose from all CSV rows, sensor vs forecast delta
- Guidance card with context-aware advice based on the latest sensor reading
- Scrollable recent sensor readings showing per-row UV, temperature, humidity, and burn time

### 6.5 Profile Persistence

User preferences are saved to `localStorage` and restored on page load. Changes trigger immediate re-render with updated calculations.

---

## 7. Time-Series Data Sources

### Source 1: Open-Meteo Environmental Data
- **Nature:** External environmental sensor network (satellite + ground stations)
- **Variables:** UV index, temperature, humidity, cloud cover, wind speed, precipitation, sunrise/sunset
- **Granularity:** Hourly and daily
- **Storage:** CSV files in `data/logs/`

### Source 2: User Exposure Events
- **Nature:** User-generated behavioural data
- **Variables:** Event timestamp, minutes outdoors, sunscreen SPF used, free-text notes
- **Granularity:** Per-event (irregular time series)
- **Storage:** SQLite table `user_exposure_events`
- **API:** POST/GET `/profiles/{user_id}/exposure-events`

### Source 3: Wearable UV Sensor Feed (Dollatek)
- **Nature:** On-body sensor data collected via Bluetooth from a wearable UV module
- **Variables:** UV index, device temperature, relative humidity, sensor status, context notes
- **Granularity:** Every 10 seconds (high-frequency time series)
- **Collection period:** 12 days (2026-03-11 to 2026-03-22), London
- **Storage:** `data/logs/wearable_uv_sensor_feed.csv` (69,132 rows)
- **API:** GET `/wearable-sensor-feed?limit=N`

These three sources are fundamentally different in nature: (1) external environmental satellite/station data collected passively, (2) human behavioural data logged actively, and (3) on-body sensor measurements captured at high frequency by a wearable device.

---

## 8. Technology Stack

| Component | Technology | Version |
|-----------|-----------|---------|
| Language | Python | 3.11.9 |
| Backend framework | FastAPI | 0.116.1 |
| ASGI server | Uvicorn | 0.35.0 |
| ML framework | PyTorch | (latest) |
| Database | SQLite | 3.x (stdlib) |
| Data source | Open-Meteo API | Free, no auth |
| Frontend | Vanilla HTML/CSS/JS | — |
| Data processing | Pandas, NumPy | — |
| Notebooks | Jupyter | — |

---

## 9. File Tree

```
Sunburn and Vitamin D/
├── Context.md                              ← This file
├── run_frontend.bat                        ← Launches HTTP server + browser
│
├── 01_uv_weather_data_logging.ipynb        ← Data acquisition
├── 02_rule_based_sunburn_vitd.ipynb        ← Rule-based estimation
├── 03_lstm_uv_cloud_forecasting.ipynb      ← LSTM training & inference
│
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py                         ← FastAPI app + endpoints
│       ├── risk_engine.py                  ← Formulas + recommendation engine
│       ├── schemas.py                      ← Pydantic models
│       ├── services.py                     ← CSV data readers
│       ├── storage.py                      ← SQLite operations
│       ├── notifier.py                     ← 6 AM notification scheduler
│       └── config.py                       ← Paths + defaults
│
├── frontend/
│   ├── index.html                          ← App shell
│   ├── styles.css                          ← 4 dynamic themes
│   └── app.js                              ← Logic + rendering
│
├── data/
│   ├── logs/
│   │   ├── hourly_weather_uv_log.csv
│   │   ├── daily_weather_uv_log.csv
│   │   ├── hourly_risk_vitd_estimates.csv
│   │   ├── daily_risk_vitd_summary.csv
│   │   ├── forecast_uv_cloud_mc_dropout.csv
│   │   ├── forecast_health_metrics_mc_dropout.csv
│   │   └── wearable_uv_sensor_feed.csv     ← 12-day Dollatek sensor log
│   └── models/
│       ├── lstm_uv_cloud_mc_dropout.pt
│       ├── scaler_x_params.json
│       ├── scaler_y_params.json
│       └── lstm_training_meta.json
```

---

## 10. Implementation Log

| Date | Milestone |
|------|-----------|
| 2026-02-26 | Notebook 01: Open-Meteo data logging (hourly + daily CSV pipeline) |
| 2026-02-26 | Notebook 02: Rule-based sunburn risk + vitamin D formulas |
| 2026-02-26 | Notebook 03: LSTM forecasting with MC Dropout uncertainty |
| 2026-02-26 | Initial frontend CSV-reading dashboard |
| 2026-03-22 | FastAPI backend: 10 endpoints, SQLite storage, notification scheduler |
| 2026-03-22 | User exposure events as second time-series source |
| 2026-03-22 | Frontend rewrite: beach theme, 4 dynamic themes, 3 tabs, side panel |
| 2026-03-22 | Formula upgrade: MED-based skin multipliers, SPF support, safe window, recommendation engine |
| 2026-03-22 | Wearable UV sensor data collection: 12-day Dollatek sensor feed (69,132 rows, 10-sec intervals) |
| 2026-03-22 | Wearable tab + conditional sensor exposure panels in Sun Safety and Vitamin D tabs |

---

## 11. Key Design Decisions

1. **MED-based multipliers over linear:** Literature values (200–1000 J/m²) give non-linear skin type scaling that matches clinical reality — Type 6 is 5× more resilient than Type 1, not 6×.

2. **Safe window concept:** Instead of separately showing "high burn risk" and "go get vitamin D" (which seems contradictory), the app calculates a single safe window that tells the user exactly how long they can be outside and how much vitamin D they'll gain.

3. **SPF in both formulas:** Sunscreen extends burn time but also blocks vitamin D production. The app surfaces this trade-off explicitly, advising brief unprotected exposure at moderate UV (3–5) before applying sunscreen.

4. **Client-side formula mirroring:** The frontend replicates the backend formulas so the UI updates instantly when the user changes skin type or SPF — no API round-trip needed for profile changes.

5. **Open-Meteo (no API key):** Chosen for reproducibility and zero-cost deployment. Provides hourly UV index, which is the single most important variable for both sunburn and vitamin D calculations.

6. **User exposure events as 2nd source:** Satisfies the "two time-series of different nature" requirement — environmental sensor data vs. human behavioural data.

7. **Dollatek wearable UV sensor as 3rd source:** Provides high-frequency on-body UV measurements that complement the satellite-derived Open-Meteo data. The sensor captures real wearing-position effects (angle attenuation, clothing coverage, body-heat offset) that a weather station cannot observe, giving the app a ground-truth UV signal for personalised exposure tracking.
		- Falls back to sensible defaults if CSV loading fails.
- 2026-02-26: Improved predictive model training configuration in `03_lstm_uv_cloud_forecasting.ipynb`.
	- Increased training history from 3 years to 5 years (`~1825` daily rows, `~43800` hourly rows).
	- Added more API weather parameters:
		- `apparent_temperature`, `dew_point_2m`, `wind_speed_10m`, `wind_direction_10m`, `wind_gusts_10m`
	- Expanded daily engineered feature set to include aggregates from the new parameters.
	- Eased early stopping and extended training budget:
		- `max_epochs`: `80`
		- `early_stopping_patience`: `15`
		- `early_stopping_min_delta`: `1e-4`
	- Added optimizer and scheduler refinements:
		- Adam with `weight_decay=1e-4`
		- `ReduceLROnPlateau` scheduler for LR decay on stagnant validation loss
	- Re-ran training + inference and refreshed frontend-consumed outputs.
- 2026-02-26: Scope updated to London-focused next-day forecasting only.
	- Removed `t+2` targets and evaluation from `03_lstm_uv_cloud_forecasting.ipynb`.
	- Model now predicts only `t+1` UV and cloud metrics.
	- Forecast and health export CSVs now contain one horizon row (`t+1`) per run.
- 2026-02-26: Added Windows launcher for frontend preview.
	- New file: `run_frontend.bat`
	- Starts a local HTTP server and opens `frontend/index.html` automatically.

## Current Artifacts
- Notebook: `01_uv_weather_data_logging.ipynb`
- Notebook: `02_rule_based_sunburn_vitd.ipynb`
- Notebook: `03_lstm_uv_cloud_forecasting.ipynb`
- Frontend: `frontend/index.html`
- Output CSVs:
	- `data/logs/hourly_weather_uv_log.csv`
	- `data/logs/daily_weather_uv_log.csv`
	- `data/logs/hourly_risk_vitd_estimates.csv`
	- `data/logs/daily_risk_vitd_summary.csv`
	- `data/logs/historical_hourly_openmeteo.csv`
	- `data/logs/historical_hourly_openmeteo_v2.csv`
	- `data/logs/forecast_uv_cloud_mc_dropout.csv`
	- `data/logs/forecast_health_metrics_mc_dropout.csv`
	- `data/logs/wearable_uv_sensor_feed.csv`

## Next Step (Planned)
- Expose the logging function through a simple FastAPI endpoint for server-side scheduled logging.
