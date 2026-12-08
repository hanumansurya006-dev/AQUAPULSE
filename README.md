# AquaPulse-BLR

**Real-time urban waterlogging and flash-flood risk intelligence, with a smart commute assistant for Bengaluru.**

AquaPulse-BLR fuses OpenWeatherMap rainfall, TomTom congestion, OpenStreetMap routing and a curated map of Bengaluru's flood-prone junctions into a single dashboard. Citizens get ranked, flood-scored alternative routes; officials get automatic red alerts, an audit trail and a printable A4 advisory order.

> Flood risk here is **modelled** from rainfall, terrain, drainage and reported history. It is not a BBMP flood observation or an official warning. In an emergency call **112**.

---

## Contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Project structure](#project-structure)
4. [Quick start](#quick-start)
5. [Configuration](#configuration)
6. [Risk model](#risk-model)
7. [API](#api)
8. [Demo script](#demo-script)
9. [Tests](#tests)
10. [Docker](#docker)
11. [Deployment](#deployment)
12. [Data sources and limitations](#data-sources-and-limitations)
13. [Acceptance criteria](#acceptance-criteria)

---

## Features

### Flood Detection — Citizen
- Two location fields with **type-ahead, local gazetteer chips and voice input** (English `en-IN`, Kannada `kn-IN`, Hindi `hi-IN`, Tamil `ta-IN`, Telugu `te-IN`).
- **Three alternative routes** ranked by flood risk plus a bounded time penalty. OSRM supplies real road geometry; if OSRM is unreachable a deterministic corridor generator takes over so the demo still compares routes.
- Each card shows distance, ETA with live traffic delay, risk score 0–100 with a colour + icon + text label, and the hotspots within a 150 m buffer of the route.
- The safest option carries a **Recommended · Flood-safe** badge.
- **Map is hidden until "Show Map"** is pressed. Green / amber / orange / red polylines, hotspot markers, start and end pins, legend.
- Shareable deep link (`/?from=…&to=…&route=R1`), copy summary, WhatsApp and SMS text.

### Flood Detection — Official
- Always-visible monitoring map with **ward polygons, hotspot layers, a rainfall overlay and an optional history heatmap**.
- **Automatic red alerts:** the evaluator runs every `ALERT_EVAL_INTERVAL_SEC` (5 min) and immediately after a demo rainfall change. Every ward above the threshold is persisted as an alert with dedupe and cooldown; the browser receives it over **WebSocket** (polling fallback) and shows a full-screen modal with an audible **Web Audio alarm**, Mute and Acknowledge. Acknowledgement stores the officer and timestamp.
- **Simulated heavy-rain slider** (DEMO_MODE) that forces a red alert live during the review.
- **Generate Official Order:** A4 view with order number, IST date/time, issuing authority, affected wards and scores, directives, an inline **SVG map snapshot**, signature block and a stamped "ISSUED" mark. `@media print` hides all controls and forces exact colours.
- **Citizen crowd reports** (pin, optional photo, depth, note) that add a small, capped boost to the hotspot's score.

### Traffic, Fare & Reminders
- Pickup / drop with voice and quick destination chips: Majestic, Kempegowda Airport, Electronic City, Whitefield.
- **BMTC options** from a bundled GTFS-style teaching dataset: Vayu Vajra, Vajra AC and Ordinary, with the stop-by-stop path, a **stage-based fare** (₹10–₹65 ordinary; higher for Vajra and airport), three upcoming arrivals with delayed vs scheduled times, and occupancy.
- **TomTom flow and incidents** adjust the ETA and list closures/accidents on the corridor (clearly-labelled simulation without a key).
- **Living map** of the chosen corridor with simulated buses moving along the polyline from the server clock.
- **Reminders:** leave-by time, peak-hour warning, rain on the route, waterlogging near the route, and optional browser notifications.

### Engineering
- Pydantic Settings for every variable; nothing hard-coded, no keys in the repo.
- One shared `httpx.AsyncClient` with timeout, `asyncio.Semaphore`, retries with exponential backoff and jitter.
- **Cache fallback:** last-known-good snapshot is served while younger than `CACHE_MAX_AGE_SEC`; older data is returned with `stale: true` and a "Data may be outdated" badge.
- SQLAlchemy + SQLite persistence (hotspots, weather, traffic, risk evaluations, alerts, orders, routes, stops, fares, reminders, crowd reports). Redis is an optional mirror for the cache.
- APScheduler jobs: upstream refresh every 15 min and risk evaluation every 5 min.
- Rate limiting, request validation, graceful provider failures, and an offline-first UI (no key required to run).
- 23 unit tests for the risk engine, route scoring and cache/staleness fallback.

---

## Architecture

```
Browser (HTML/CSS/vanilla JS + Leaflet + Web Speech + Web Audio)
   │  REST /api/*        WebSocket /ws/alerts
   ▼
FastAPI (app/main.py, uvicorn)
   ├── routers: flood · transit · alerts · system
   ├── services
   │     weather · traffic · risk · routing · transit · alerts · orders · geocode
   ├── config (Pydantic Settings) · http_client (httpx, semaphore, retries)
   ├── scheduler (APScheduler: refresh 900 s, evaluate 300 s)
   └── repo (SQLAlchemy → SQLite; optional Redis cache)
   │
   ▼
OpenWeatherMap · TomTom · OSRM · Nominatim · bundled hotspot/BMTC data
```

**Refresh vs evaluation:** upstream calls happen every `REFRESH_INTERVAL_SEC` (respecting free-tier quotas). The risk evaluator runs every `ALERT_EVAL_INTERVAL_SEC` on the cached snapshot, so a red alert appears within one evaluation cycle without extra API calls.

---

## Project structure

```
.
├── app/
│   ├── main.py              # FastAPI app, lifespan, rate limit, static mount
│   ├── config.py            # Pydantic Settings, weights, thresholds
│   ├── http_client.py       # shared AsyncClient, semaphore, backoff retries
│   ├── cache.py             # TTL/JSON cache + optional Redis mirror
│   ├── models.py            # SQLAlchemy ORM (11 tables)
│   ├── repo.py              # queries, seeding, alert/order persistence
│   ├── risk_engine.py       # pure risk + route scoring maths
│   ├── seed.py              # wards, 13 hotspots, 40 places, 14 BMTC routes
│   ├── scheduler.py         # APScheduler jobs
│   ├── timeutil.py          # ISO-UTC and IST helpers
│   ├── routers/             # flood, transit, alerts, system
│   └── services/            # weather_service, traffic_service, risk_service,
│                            # route_service, transit_service, alert_service,
│                            # order_service, geocode
├── frontend/
│   ├── index.html           # two tabs, citizen/official, modals, print sheet
│   ├── styles.css           # responsive, accessible, A4 print rules
│   ├── app.js               # core: status, tabs, voice, maps, alerts, order
│   ├── flood.js             # route cards, official layers, rain simulator, reports
│   ├── transit.js           # BMTC cards, reminders, live buses
│   └── favicon.svg
├── tests/                   # pytest: risk engine, route scoring, cache fallback
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── DEMO.md                  # step-by-step review script
└── README.md
```

---

## Quick start

Requires **Python 3.11+** (works on 3.13) and no API keys to explore the demo.

```bash
python -m venv .venv
# Windows (Git Bash / PowerShell)
source .venv/Scripts/activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env        # optional: paste real keys into .env
uvicorn app.main:app --reload
```

Open **<http://127.0.0.1:8000/>**. API docs at `/docs`, health at `/api/health`.

**Windows one-liner** using the bundled environment:

```bash
.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

Or just double-click **`run.bat`** (or type `run` in the project folder): it starts the server and opens the dashboard in your browser once it is healthy. `Ctrl+C` in that window stops it.

> `DEMO_MODE=true` in `.env` (default in `.env.example`) keeps the app fully usable without keys: rainfall is simulated, traffic is modelled from IST rush hours, routing uses real OSRM/Nominatim when internet is available and an offline corridor generator when not.

### Bring your own keys
Add them to `.env` only — never to source, the frontend or the repository:

```dotenv
OWM_API_KEY=…
TOMTOM_API_KEY=…
```

With a key the app fetches live ward rainfall (`/data/2.5/weather` + one 24 h `/data/2.5/forecast`) and live TomTom flow/incidents. Without a key those layers are marked `simulated` / `estimated`.

---

## Configuration

All values are read by `app/config.py` from the environment or `.env`.

| Variable | Purpose | Default |
|---|---|---|
| `OWM_API_KEY` | OpenWeatherMap key | empty → simulated |
| `TOMTOM_API_KEY` | TomTom traffic/routing key | empty → estimated |
| `REFRESH_INTERVAL_SEC` | Upstream weather/traffic refresh | `900` |
| `HTTP_TIMEOUT_SEC` | Per-request outbound timeout | `10` |
| `MAX_CONCURRENT_REQUESTS` | Shared `asyncio.Semaphore` size | `8` |
| `WEATHER_RETRIES` | Weather retries with backoff | `2` |
| `CACHE_MAX_AGE_SEC` | Oldest cached snapshot still served | `3600` |
| `ALERT_EVAL_INTERVAL_SEC` | Risk evaluation cadence | `300` |
| `DEMO_MODE` | Enables the heavy-rain simulator | `true` |
| `DATABASE_URL` | SQLAlchemy URL | `sqlite:///./aquapulse.db` |
| `REDIS_URL` | Optional Redis cache | empty (in-memory) |
| `UPLOAD_DIR` | Crowd-report photos | `uploads` |
| `OSRM_BASE_URL` | OSRM endpoint | public demo server |
| `NOMINATIM_BASE_URL` | Geocoder endpoint | public Nominatim |

Risk weights and capacities are settings too: `WEIGHT_RAIN` (0.42), `WEIGHT_CUMULATIVE` (0.30), `WEIGHT_HISTORY` (0.12), `WEIGHT_ELEVATION` (0.10), `WEIGHT_DRAINAGE` (0.06), `RAIN_CAPACITY_MM_HR` (40), `CUMULATIVE_CAPACITY_MM` (150), `ALERT_THRESHOLD` (80), `ALERT_COOLDOWN_SEC` (1800), `HOTSPOT_BUFFER_M` (150). Weights are normalised at load.

---

## Risk model

```
risk = 100 × ( w1·R̂ + w2·Ĉ + w3·H + w4·E + w5·D ) + crowd_bonus
R̂ = min(rain_mm_hr / 40, 1)      Ĉ = min(24h_mm / 150, 1)
H = hotspot history (0–1)        E = low-elevation factor (0–1)
D = poor-drainage factor (0–1)   crowd_bonus ≤ 15
```

| Band | Score | Colour | Icon |
|---|---|---|---|
| Low | `< 30` | green `#18855f` | ✓ |
| Moderate | `30 – 60` | amber `#c98a00` | ! |
| High | `> 60 – 80` | orange `#d05a12` | ▲ |
| Severe / red alert | `> 80` | red `#b3261e` | ✕ |

**Route score:** every hotspot within 150 m of the route (Shapely, metric projection) contributes. `route_risk = 0.6 × strongest + 0.4 × distance-weighted mean`, then `rank = route_risk + min(25, 2.5 × (ETA − fastest ETA))`. The lowest rank is the Recommended / Flood-safe route; the safest route can therefore beat a slightly faster wet route.

Every band is always shown with an icon and a text label, never colour alone.

---

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/geocode?q=&lang=` | Bengaluru-biased search (local gazetteer → Nominatim) |
| `GET` | `/api/places/popular` | Chips, demo pairs, languages |
| `POST` | `/api/flood/routes` | `{from,to}` → 3 ranked routes + GeoJSON geometry |
| `GET` | `/api/flood/hotspots` | Hotspots + wards as GeoJSON |
| `GET` | `/api/flood/status` | City/ward risk, rainfall, freshness, active alerts |
| `GET` | `/api/flood/history?days=30` | Heatmap data (observed + modelled baseline) |
| `POST` | `/api/flood/reports` | Multipart crowd report (pin, depth, note, photo ≤2 MB) |
| `GET` | `/api/flood/reports` | Recent reports |
| `POST` | `/api/demo/rainfall` | `{mm_hr}` → simulate rain and evaluate alerts |
| `DELETE` | `/api/demo/rainfall` | Return to live/simulated weather |
| `POST` | `/api/demo/outage` | `{enabled}` → simulate an upstream outage and serve cached data |
| `WS` | `/ws/alerts` | `hello`, `risk_update`, `alert`, `ack`; `ping`→`pong` fallback |
| `GET` | `/api/alerts` | Alert log, active alerts, threshold/cooldown |
| `POST` | `/api/alerts/{id}/ack` | `{acknowledged_by}` → acknowledgement audit |
| `POST` | `/api/orders` | Issue an official order |
| `GET` | `/api/order/{id}` | Order with affected wards and map snapshot |
| `POST` | `/api/transit/options` | `{pickup,drop}` → BMTC options, fares, reminders |
| `GET` | `/api/transit/buses/{route_id}/live` | Simulated positions from the server clock |
| `GET` | `/api/transit/routes` | BMTC route list |
| `GET` | `/api/traffic/flow?route_id=` | Per-stop flow samples |
| `GET` | `/api/traffic/incidents?route_id=` | Incidents on a corridor |
| `GET` | `/api/reminders` | Latest trip reminders (generic if none planned) |
| `GET` | `/api/health` | Upstream status, cache age, scheduler, WS clients |
| `GET` | `/api/meta` | Weights, thresholds, providers, city bbox |

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/flood/routes \
  -H 'Content-Type: application/json' \
  -d '{"from":"Avalahalli (Yelahanka)","to":"Yelahanka"}'
```

---

## Demo script

The full review script with expected results is in **[DEMO.md](DEMO.md)**. Short version:

1. Dashboard + status strip: rainfall, city risk, "updated N min ago".
2. Citizen: **Avalahalli → Yelahanka** by voice (Kannada/Hindi), compare three route cards, press **Show Map**.
3. Official: drag **Simulate heavy rain** to ~65 mm/hr → red modal, alarm, **Mute**, **Acknowledge**.
4. **Generate Official Order** → A4 print preview with the map.
5. Traffic tab: **Majestic → Whitefield**, fares/ETAs/reminders → **View on Map** for buses.
6. Press **Simulate upstream outage** (or disconnect the network): cached data with the **Data may be outdated** badge, then **Restore upstream**.

---

## Tests

```bash
python -m pytest tests -v
```

Covers:
- risk band boundaries exactly as specified (30 / 60 / 80),
- low risk for dry weather, red for cloudburst, monotonic rain response,
- weight normalisation, crowd-bonus cap,
- route aggregation, distance weighting, bounded time penalty, safest-route ranking,
- cache age reporting, fresh-cache fallback, stale marking, unavailable state, negative-rain validation.

---

## Docker

```bash
cp .env.example .env
docker compose up --build
```

- `web` serves the API and dashboard on <http://localhost:8000>.
- `cache` is an optional Redis instance; the app degrades to memory if Redis is absent.
- SQLite lives on the `aquapulse-data` volume, so restarts keep alerts, orders and history.

## Deployment

**Render / Railway (HTTPS is required for microphone and notifications):**

- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health check path: `/api/health`
- Add `OWM_API_KEY`, `TOMTOM_API_KEY`, `DEMO_MODE`, `ALERT_EVAL_INTERVAL_SEC`, `REFRESH_INTERVAL_SEC` in the dashboard's environment/secrets UI — never in the repo.
- Free tiers use an ephemeral filesystem: mount a disk (Render) or volume (Railway) for `DATABASE_URL`/`UPLOAD_DIR` if alerts and orders must survive deploys. Set `REDIS_URL` only if you add a Redis instance.
- The dashboard is served by FastAPI from the same origin, so no CORS or separate static host is needed.

---

## Data sources and limitations

- **Hotspots, ward polygons and BMTC data are approximations** curated for a teaching demo, not official BBMP/BMTC records. Fares are stage estimates; bus positions are simulated from the clock.
- Routing uses the public OSRM demo server and Nominatim (rate-limited, no SLA). Both are cached; a failure triggers clearly-labelled estimates.
- Rainfall is OWM `1h` accumulation at ward centres; "cumulative 24h" is the next 24 h forecast sum, not gauge data.
- Crowd reports are unverified and only add up to 15 points. Photos are size/type checked and stored locally.
- No authentication is included: the acknowledgement name is free text and the API is for a single demonstration deployment. Add login before any real municipal use.
- Radar gap: Bengaluru's official flood data and BBMP control-room feeds are not public APIs.

## Acceptance criteria

| Requirement | Where |
|---|---|
| Map hidden by default; opens only on user action | `#citizen-map-card[hidden]`, `Show Map` / `View on Map` toggles |
| Voice input in English, Kannada and Hindi (Chrome) | `frontend/app.js` `startVoice()`, language `<select>` |
| Red alert fires and logs within one evaluation cycle | `AlertService.evaluate()` — 5 min scheduler + immediate after slider |
| Printed order is one A4 page with the map | `styles.css` `@media print`, inline `orderMapSvg()` snapshot |
| Runs with one command after env is filled; survives API failure | `uvicorn app.main:app`, cache fallback and stale badge |

## Tech stack

Python 3.11+, FastAPI, Pydantic Settings, httpx, APScheduler, SQLAlchemy + SQLite, Shapely, optional Redis · Leaflet 1.9, vanilla JS, Web Speech API, Web Audio API · OpenWeatherMap, TomTom, OSRM, Nominatim.
