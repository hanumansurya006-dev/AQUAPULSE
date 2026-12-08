/* AquaPulse-BLR — traffic, fare and reminders tab */
(function () {
  "use strict";

  const A = window.AQ;
  const $ = A.$;

  let plan = null;
  let busTimer = null;
  let busGroup = null;

  async function loadChips() {
    try {
      const data = await A.loadPlaces();
      const destinations = data.transit_destinations || ["Majestic", "Kempegowda International Airport", "Electronic City", "Whitefield"];
      $("#transit-chips").innerHTML = destinations
        .map(
          (place) => `<button class="chip" type="button" data-drop="${A.esc(place)}">${A.esc(place)}</button>`
        )
        .join("");
    } catch (error) {
      /* optional */
    }
  }

  async function searchTransit() {
    const pickup = $("#pickup-input").value.trim();
    const drop = $("#drop-input").value.trim();
    if (!pickup || !drop) {
      A.callout(
        "#transit-message",
        "<strong>Add both places</strong>Enter where you are starting and where you are going.",
        "warn"
      );
      $("#pickup-input").focus();
      return;
    }
    A.hideCallout("#transit-message");
    const button = $("#find-transit");
    A.setBusy(button, true, "Matching buses…");
    try {
      const data = await A.api("/api/transit/options", {
        method: "POST",
        body: { pickup, drop, lang: A.voiceCode() },
      });
      plan = data;
      selected = data.options && data.options[0] ? data.options[0].id : null;
      renderTransit(data);
      if (!$("#transit-map-card").hidden && data.options.length) {
        showOnMap(data.options[0]);
      }
    } catch (error) {
      A.callout("#transit-message", `<strong>Could not plan the trip</strong>${A.esc(error.message)}`, "error");
    } finally {
      A.setBusy(button, false);
    }
  }

  function reminderIcon(severity) {
    if (severity === "severe") return "!";
    if (severity === "warning") return "!";
    if (severity === "ok") return "✓";
    return "i";
  }

  function renderReminders(reminders) {
    return (
      `<div class="card">
        <div class="card-head"><h3>Reminders</h3><span class="pill">${reminders.length}</span></div>
        <div class="reminders">` +
      reminders
        .map(
          (reminder) => `<div class="reminder ${A.esc(reminder.severity || "info")}">
            <span class="icon" aria-hidden="true">${reminderIcon(reminder.severity)}</span>
            <div><strong>${A.esc(reminder.title)}</strong><p>${A.esc(reminder.message)}</p></div>
          </div>`
        )
        .join("") +
      `</div></div>`
    );
  }

  function optionCard(option, data) {
    const nextBuses = (option.next_buses || [])
      .map(
        (bus) =>
          `<li><b>${A.esc(bus.estimated_at)}</b> <span class="late">(${bus.delay_min ? "+" + bus.delay_min + " min" : "on time"})</span>` +
          ` · sched ${A.esc(bus.scheduled_at)}</li>`
      )
      .join("");
    const path = (option.path || [])
      .map((stop, index) => {
        if (index === 0 || index === option.path.length - 1 || index === option.path.length - 2) {
          return `<span class="stop">${A.esc(stop)}</span>`;
        }
        return A.esc(stop);
      })
      .join('<span class="arrow" aria-hidden="true">→</span>');

    const classTag = option.service_class.includes("Vajra") || option.service_class.includes("Vayu")
      ? "class-tag vajra"
      : "class-tag";

    return `
      <article class="card transit-card" data-option="${A.esc(option.id)}" aria-label="Bus option ${A.esc(
      option.short_name
    )}">
        <div class="transit-head">
          <span class="route-number">${A.esc(option.short_name)}</span>
          <span class="${classTag}">${A.esc(option.service_class)}</span>
          ${option.badge ? `<span class="badge best">${A.esc(option.badge)}</span>` : ""}
          <span class="badge source">${A.esc(option.busy)}</span>
          ${option.transfer ? `<span class="badge source">Change at ${A.esc(option.transfer.stop_name)}</span>` : ""}
        </div>
        <p class="path">${path}</p>
        <div class="route-metrics">
          <div class="metric"><span>Total fare</span><strong>₹${option.fare}</strong><small>${A.esc(
      option.fare_breakdown
    )}</small></div>
          <div class="metric"><span>ETA</span><strong>${option.eta_min} min</strong><small>arrive ${A.esc(
      option.arrival_at
    )}</small></div>
          <div class="metric"><span>Walk</span><strong>${option.walk_km} km</strong><small>${option.walk_min} min</small></div>
          <div class="metric"><span>Delay</span><strong>+${option.delay_min} min</strong><small>${A.esc(
      option.traffic_level
    )} traffic</small></div>
        </div>
        <p class="muted small">Board at ${A.esc(option.board_stop.name)} · alight at ${A.esc(
      option.alight_stop.name
    )} · ${option.stops_count} stops · rain buffer ${option.rain_buffer_min} min</p>
        <ul class="bus-times" aria-label="Next arrivals">${nextBuses}</ul>
        <div class="route-foot">
          <button class="btn small" type="button" data-view="${A.esc(option.id)}">View on map</button>
          <button class="btn small ghost" type="button" data-live="${A.esc(
            option.route_id
          )}">Live bus positions</button>
          <a class="btn small ghost" href="https://wa.me/?text=${encodeURIComponent(
            `Bus ${option.short_name} from ${option.board_stop.name} to ${option.alight_stop.name}: ₹${option.fare}, ~${option.eta_min} min, leave by ${option.leave_by}.`
          )}" target="_blank" rel="noopener">Share</a>
        </div>
        <p class="muted small">${A.esc(data.data_note || "")}</p>
      </article>`;
  }

  function renderTransit(data) {
    const container = $("#transit-results");
    if (!data.options || !data.options.length) {
      container.innerHTML = `<div class="card empty-state"><strong>No bus option found</strong>${A.esc(
        data.message || "Try another pair of places."
      )}</div>`;
      return;
    }
    const traffic = data.traffic || {};
    const weather = data.weather || {};
    const best = data.options[0];
    const summary =
      `<div class="card">
        <div class="transit-summary">
          <span class="badge source">${A.esc(data.pickup.name)} → ${A.esc(data.drop.name)}</span>
          <span class="badge source">${A.esc(traffic.level || "")} traffic · ${Number(
        traffic.average_congestion_percent || 0
      ).toFixed(0)}% congestion</span>
          <span class="badge source">${Number(weather.rainfall_mm_hr || 0).toFixed(1)} mm/hr · ${A.esc(
        weather.condition || ""
      )}</span>
          ${traffic.peak_hour ? '<span class="pill demo">Peak hour</span>' : ""}
        </div>
        <div class="two-col" style="align-items:end">
          <div>
            <span class="status-label" style="color:#63767f">Leave by</span>
            <p class="leave-by">${A.esc(best.leave_by)}</p>
            <p class="muted small">to catch the ${A.esc(best.short_name)} at ${A.esc(
        best.next_buses[0] ? best.next_buses[0].estimated_at : "—"
      )} from ${A.esc(best.board_stop.name)}.</p>
          </div>
          <div>
            <span class="status-label" style="color:#63767f">Cheapest option</span>
            <p class="leave-by" style="font-size:1.5rem">₹${best.fare}</p>
            <p class="muted small">${data.options.length} options ranked by time and fare.</p>
          </div>
        </div>
      </div>`;

    container.innerHTML =
      summary +
      `<h3 style="margin:.2rem 0">BMTC options</h3>` +
      data.options.map((option) => optionCard(option, data)).join("") +
      renderReminders(data.reminders || []) +
      `<p class="muted small">Fares follow the BMTC stage slab in the bundled dataset. Live bus markers move by the server clock.</p>`;

    container.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        const option = data.options.find((item) => item.id === button.dataset.view);
        if (option) showOnMap(option);
      });
    });
    container.querySelectorAll("[data-live]").forEach((button) => {
      button.addEventListener("click", () => {
        showOnMap(best);
        startBusPolling(button.dataset.live);
      });
    });

    if (window.Notification && Notification.permission === "granted") {
      notifyReminder(data.reminders || []);
    }
  }

  function notifyReminder(reminders) {
    const urgent = reminders.find((reminder) => reminder.severity === "severe" || reminder.kind === "leave_by");
    if (!urgent) return;
    try {
      new Notification("AquaPulse trip reminder", {
        body: `${urgent.title}. ${urgent.message}`,
        tag: "aquapulse-reminder",
      });
    } catch (error) {
      /* ignore */
    }
  }

  function openTransitMap() {
    const card = $("#transit-map-card");
    const button = $("#toggle-transit-map");
    card.hidden = false;
    button.setAttribute("aria-expanded", "true");
    button.textContent = "Hide Map";
    const map = A.ensureMap("transit");
    if (map) setTimeout(() => map.invalidateSize(), 160);
  }

  function toggleTransitMap() {
    const card = $("#transit-map-card");
    const button = $("#toggle-transit-map");
    if (card.hidden) {
      openTransitMap();
      if (plan && plan.options.length) showOnMap(plan.options[0]);
    } else {
      card.hidden = true;
      button.setAttribute("aria-expanded", "false");
      button.textContent = "View on Map";
      stopBusPolling();
    }
  }

  function showOnMap(option) {
    if (!option) return;
    openTransitMap();
    const meta =
      option.transfer ? "moderate" : Number(option.delay_min) > 10 ? "high" : "low";
    const pseudo = {
      id: option.id,
      risk_level: meta,
      source: "bmtc",
      geometry: {
        type: "LineString",
        coordinates: (option.geometry || []).map((pair) => [pair[1], pair[0]]),
      },
      hotspots: (plan.hotspots_near_route || []).map((spot) => ({
        name: spot.name,
        lat: spot.lat,
        lon: spot.lon,
        risk_score: spot.risk_score,
        risk_label: spot.risk_label,
        distance_m: spot.distance_km * 1000,
      })),
    };
    A.drawRoute("transit", pseudo, {
      from: plan.pickup.name,
      to: plan.drop.name,
    });
    startBusPolling(option.route_id);
  }

  function busMarkers() {
    const map = A.ensureMap("transit");
    if (!map) return null;
    if (!busGroup) busGroup = window.L.layerGroup().addTo(map);
    return busGroup;
  }

  function startBusPolling(routeId) {
    stopBusPolling();
    pollBuses(routeId);
    busTimer = setInterval(() => pollBuses(routeId), 15000);
  }

  function stopBusPolling() {
    if (busTimer) {
      clearInterval(busTimer);
      busTimer = null;
    }
  }

  async function pollBuses(routeId) {
    if (!routeId) return;
    const group = busMarkers();
    if (!group || typeof window.L === "undefined") return;
    try {
      const data = await A.api(`/api/transit/buses/${encodeURIComponent(routeId)}/live`);
      group.clearLayers();
      (data.positions || []).forEach((bus) => {
        window.L.circleMarker([bus.lat, bus.lon], {
          radius: 8,
          color: "#ffffff",
          weight: 2,
          fillColor: "#145c8f",
          fillOpacity: 1,
        })
          .addTo(group)
          .bindPopup(
            `<b>Bus ${A.esc(data.route_name || routeId)}</b><br>Vehicle ${A.esc(bus.vehicle_id)}<br>` +
              `Next stop: ${A.esc(bus.next_stop)}<br>Delay ${Number(bus.delay_min).toFixed(1)} min · ${Number(
                bus.speed_kmh
              ).toFixed(0)} km/h`
          );
      });
      const note = $("#transit-live-note");
      note.textContent =
        `Live buses updated ${A.timeAgo(data.generated_at)} · ${data.source} positions along the corridor. ` +
        "These are simulated from the server clock, not a live BMTC feed.";
      const incidents = await A.api(`/api/traffic/incidents?route_id=${encodeURIComponent(routeId)}`).catch(() => null);
      if (incidents && incidents.incidents && incidents.incidents.length) {
        note.textContent +=
          " Incidents on this corridor: " +
          incidents.incidents
            .slice(0, 3)
            .map((item) => `${item.description} (${item.delay_min ? "+" + item.delay_min + " min" : "minor"})`)
            .join("; ") +
          ".";
      }
    } catch (error) {
      stopBusPolling();
      $("#transit-live-note").textContent = error.message;
    }
  }

  async function enableNotifications() {
    if (!("Notification" in window)) {
      A.toast("This browser does not support notifications. Reminders are still shown on the page.", "error");
      return;
    }
    try {
      const permission = await Notification.requestPermission();
      if (permission === "granted") {
        A.toast("Browser reminders enabled", "ok");
        new Notification("AquaPulse reminders on", {
          body: "Rain and leave-by alerts for your chosen route will appear here.",
          tag: "aquapulse-welcome",
        });
      } else {
        A.toast("Notification permission not granted. Reminders still show on the page.", "error");
      }
    } catch (error) {
      A.toast("Could not request notification permission.", "error");
    }
  }

  function init() {
    loadChips();
    $("#transit-form").addEventListener("submit", (event) => {
      event.preventDefault();
      searchTransit();
    });
    $("#toggle-transit-map").addEventListener("click", toggleTransitMap);
    $("#hide-transit-map").addEventListener("click", toggleTransitMap);
    $("#enable-notifications").addEventListener("click", enableNotifications);

    $("#transit-chips").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-drop]");
      if (!chip) return;
      const drop = chip.dataset.drop;
      const pickup = $("#pickup-input");
      if (!pickup.value.trim()) pickup.value = drop === "Majestic" ? "Silk Board" : "Majestic";
      $("#drop-input").value = drop;
      searchTransit();
    });

  }

  A.transit = { init, searchTransit };
})();
