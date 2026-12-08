# AquaPulse-BLR — Final review demo script

**Before the review (2 minutes)**

```bash
source .venv/Scripts/activate        # Windows
pip install -r requirements.txt
cp .env.example .env                 # demo mode works without keys
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/>, click once anywhere (browsers need a gesture before audio), and check `/api/health` shows `"status": "ok"`. Stopping the scheduler is not needed; evaluation runs every 5 minutes and also immediately when the slider moves.

---

## 1. Status strip (≈20 s)

**Do:** point at the top strip.
**Say:** "Rainfall now, overall city risk and data freshness update every 30 seconds from `/api/flood/status`. The badge shows whether data is live, simulated or cached."
**Expect:** rainfall in mm/hr, a labelled risk with colour + icon, "updated N min ago", mode badge.

## 2. Citizen route planning (≈90 s)

**Do:**
1. Keep **Citizen** selected.
2. Press the microphone beside **From**, choose **ಕನ್ನಡ** or **हिन्दी** in *Voice language*, and say "Avalahalli". (Chrome + HTTPS or localhost.) If the room has no microphone, type `Avalahalli`.
3. Set **To** to `Yelahanka`.
4. Press **Find safe routes**.

**Say:** "Each route is intersected with 150 m buffers around mapped hotspots using Shapely. The card shows risk, traffic-adjusted ETA and the hotspots on the route. The recommended card minimises flood risk plus a bounded time penalty."

**Expect:** three ranked cards, the green **Recommended · Flood-safe** badge, a risk pill with icon and text, hotspot chips.

5. Press **Show Map**.

**Expect:** the map appears (it was hidden before), green/amber/red polylines for all alternatives, hotspot markers, legend. Press **Hide Map** to prove the default again if asked.

6. (Optional) Press **Copy summary & link** and open the copied link in a new tab — the same pair and route reload automatically.

## 3. Official mode and a live red alert (≈90 s)

**Do:**
1. Switch the toggle to **Official**.
2. Point at the always-visible monitoring map: wards, hotspots, rainfall circles.
3. Drag **Simulate heavy rain** to **65 mm/hr** (or press **Cloudburst**).
4. Wait two seconds.

**Expect:** a full-screen red modal, the Web Audio alarm, the list of affected wards/hotspots and the recommended action. The alert feed adds one entry per ward with a timestamp, and badges/counts update over the WebSocket.

5. Press **Mute alarm**, then **Acknowledge**.

**Expect:** the alarm stops and a toast confirms the acknowledgement time. Open `/api/alerts` in a browser tab to show `status: "acknowledged"`, `acknowledged_by`, `acknowledged_at` — the audit log.

> Every ward above 80 is stored as its own alert (deduplicated with a 30-minute cooldown). The modal aggregates them, which is why the title says "N wards affected".

## 4. Official order (≈40 s)

**Do:** edit **Issuing authority** / **Signing officer** if desired, press **Generate Official Order**, then **Print order**.

**Expect:** a single A4 page with the order number, IST date/time, authority, affected wards table, rainfall basis, six directives, an inline map snapshot with ward shapes and hotspot dots, signature lines and an ISSUED stamp. Browser print preview shows one page, controls hidden, colours preserved (`print-color-adjust: exact`).

Press **Close** when returning to the dashboard.

## 5. Traffic, fare and reminders (≈70 s)

**Do:**
1. Open the **Traffic, Fare & Reminders** tab.
2. Set **Pickup** = `Majestic`, **Drop** = `Whitefield` (or tap the Whitefield chip).
3. Press **Find buses & fares**.
4. Press **View on Map** on the top option.

**Expect:** a leave-by time, cheapest fare, BMTC cards (route number, class, stop path, ₹ fare with stage breakdown, arrival clock, three upcoming buses with delay), reminders for peak hour / rain / waterlogging, and a map with the corridor and three blue bus markers. Markers move every 15 seconds (simulated from the server clock). Incidents from `/api/traffic/incidents` are listed under the map.

5. Press **Enable reminders** (allow the browser prompt) to show the notification path.

## 6. Failure fallback (≈30 s)

**Do (the reliable way):** in the Official view, press **Simulate upstream outage**. This flips the same flag the scheduled refresh uses, makes the provider call fail, and serves the last cached snapshot.

**Expect:** the header badge shows the orange **Data may be outdated** (and the freshness note switches to *Cached data*), `/api/health` reports `degraded` and `cache.stale: true`, and ward/hotspot values remain available. Press **Restore upstream** to recover; then `/api/health` returns `ok`.

**Alternative:** disconnect Wi-Fi and press **Refresh**. With no API keys the rainfall layer is simulated locally, so the visible stale badge is best demonstrated with the outage button (or with a real `OWM_API_KEY` configured).

> The fallback path is exactly `WeatherService._fallback_to_cache()`: within `CACHE_MAX_AGE_SEC` the snapshot is served as fresh; beyond it, or during a simulated outage where freshness cannot be trusted, it is flagged stale.

---

## Emergency Q&A notes

- **"Is this a real flood warning?"** No — modelled risk from rainfall, terrain, drainage and history. Not a BBMP observation; the order is a draft valid only when signed.
- **"Why does it work without keys?"** DEMO_MODE simulates rainfall and rush-hour traffic, and routing falls back to a corridor generator. Live keys are optional and never exposed to the browser.
- **"What happens if the evaluation loop is busy?"** APScheduler `max_instances=1` and coalescing prevent overlap; alerts are deduplicated with a cooldown and persisted before broadcast.
- **"How do you know a route is safer?"** Shapely distance from the route line to each hotspot (metric projection), buffer 150 m, then `0.6 × worst + 0.4 × distance-weighted mean`, plus the time penalty. Unit tests cover the maths.
- **"Where is the voice recognition?"** Browser `SpeechRecognition` (Chrome). Server-side transcription is out of scope; the fallback message appears in unsupported browsers.

## Reset between rehearsals

```bash
# stop the server, then:
rm -f aquapulse.db
./.venv/Scripts/python.exe -m pytest tests -q
```

Deleting the database clears alerts, orders and history; seeding recreates hotspots, routes and fares on the next start.
