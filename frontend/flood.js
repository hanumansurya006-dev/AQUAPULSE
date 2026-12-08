/* AquaPulse-BLR — flood detection tab */
(function () {
  "use strict";

  const A = window.AQ;
  const st = A.state;
  const $ = A.$;
  const $$ = A.$$;

  let mode = "citizen";
  let routes = null;
  let selectedRoute = null;
  let officialLayers = null;
  let feed = [];
  let rainTimer = null;
  let sliderTouched = false;
  let reportPin = null;

  /* --------------------------------------------------------------- examples */
  async function loadChips() {
    try {
      const data = await A.loadPlaces();
      $("#route-chips").innerHTML = (data.demo_pairs || [])
        .map(
          (pair) =>
            `<button class="chip" type="button" data-from="${A.esc(pair.from)}" data-to="${A.esc(pair.to)}">${A.esc(
              pair.label
            )}</button>`
        )
        .join("");
    } catch (error) {
      /* chips are optional */
    }
  }

  /* ------------------------------------------------------------ citizen mode */
  async function searchRoutes() {
    const from = $("#from-input").value.trim();
    const to = $("#to-input").value.trim();
    if (!from || !to) {
      A.callout(
        "#citizen-message",
        "<strong>Add both places</strong>Enter a From and a To location, or tap an example trip.",
        "warn"
      );
      $("#from-input").focus();
      return;
    }
    A.hideCallout("#citizen-message");
    const button = $("#find-routes");
    A.setBusy(button, true, "Checking routes…");
    try {
      const data = await A.api("/api/flood/routes", {
        method: "POST",
        body: { from, to, lang: A.voiceCode() },
      });
      routes = data;
      selectedRoute = data.recommended_route_id;
      renderRoutes(data);
      if (!$("#citizen-map-card").hidden) {
        showRouteOnMap(selectedRoute);
      }
      const params = new URLSearchParams(window.location.search);
      if (params.get("route")) {
        const wanted = data.routes.find((route) => route.id === params.get("route"));
        if (wanted) showRouteOnMap(wanted.id);
      }
    } catch (error) {
      A.callout(
        "#citizen-message",
        `<strong>Could not plan the route</strong>${A.esc(error.message)}`,
        "error"
      );
    } finally {
      A.setBusy(button, false);
    }
  }

  function hotspotChips(route) {
    if (!route.hotspots || !route.hotspots.length) {
      return `<div class="hotspot-row"><span class="hotspot-chip"><i class="risk-dot" style="background:#18855f"></i>No mapped hotspot within 150 m</span></div>`;
    }
    return (
      `<div class="hotspot-row">` +
      route.hotspots
        .map((spot) => {
          const meta = A.riskMeta(
            spot.risk_score > 80 ? "severe" : spot.risk_score > 60 ? "high" : spot.risk_score >= 30 ? "moderate" : "low"
          );
          return `<span class="hotspot-chip" title="${A.esc(spot.name)} — ${Number(spot.distance_m).toFixed(
            0
          )} m from route"><i class="risk-dot" style="background:${meta.color}"></i>${A.esc(
            spot.name
          )} · ${meta.label} ${Number(spot.risk_score).toFixed(0)}</span>`;
        })
        .join("") +
      `</div>`
    );
  }

  function renderRoutes(data) {
    const container = $("#route-results");
    const rainfall = data.rainfall || {};
    const city = data.city_risk || {};
    const summary =
      `<p class="transit-summary">` +
      `<span class="badge source">${A.esc(data.from.name)} → ${A.esc(data.to.name)}</span>` +
      `<span class="risk-pill ${A.riskMeta(city.level).cls}">${A.esc(city.label || "—")} city risk · ${Number(
        city.score || 0
      ).toFixed(0)}/100</span>` +
      `<span class="badge source">${Number(rainfall.rainfall_mm_hr || 0).toFixed(1)} mm/hr · ${A.esc(
        rainfall.condition || ""
      )}</span>` +
      `<span class="badge source">${
        data.route_source === "osrm"
          ? "OSRM routing"
          : data.route_source === "osrm+estimated"
          ? "OSRM + estimated alternatives"
          : "Offline corridor estimate"
      }</span>` +
      `</p>`;

    const cards = data.routes
      .map((route) => {
        const meta = A.riskMeta(route.risk_level);
        const safe = route.recommended;
        const shareText =
          `${data.from.name} → ${data.to.name}: ${route.distance_km} km, ~${route.eta_min} min, ` +
          `flood risk ${route.risk_label} (${route.risk_score}/100).` +
          (route.hotspots.length ? ` Hotspots: ${route.hotspots.map((s) => s.name).join(", ")}.` : " No mapped hotspots.");
        const shareUrl = `${window.location.origin}/?from=${encodeURIComponent(
          data.from.name
        )}&to=${encodeURIComponent(data.to.name)}&route=${route.id}`;
        return `
        <article class="card route-card ${safe ? "is-best" : ""}" data-route-id="${route.id}" aria-label="${A.esc(
          route.label
        )}">
          <div class="route-head">
            <div class="route-title">
              <h3>${A.esc(route.label)}</h3>
              ${safe ? '<span class="badge best">✓ Recommended · Flood-safe</span>' : ""}
              ${route.is_fastest ? '<span class="badge source">Fastest</span>' : ""}
              <span class="badge source">${route.source === "osrm" ? "Mapped roads" : "Estimated geometry"}</span>
            </div>
            <span class="risk-pill ${meta.cls}"><span aria-hidden="true">${meta.icon}</span> ${meta.label} · ${Number(
          route.risk_score
        ).toFixed(0)}/100</span>
          </div>
          <div class="route-metrics">
            <div class="metric"><span>Distance</span><strong>${Number(route.distance_km).toFixed(1)} km</strong></div>
            <div class="metric"><span>Travel time</span><strong>${route.eta_min} min</strong><small>${
              route.traffic_delay_min ? "+" + route.traffic_delay_min + " min traffic" : "no traffic delay"
            }</small></div>
            <div class="metric"><span>Flooded spots</span><strong>${route.flooded_count}</strong><small>of ${
              route.hotspots.length
            } on route</small></div>
            <div class="metric"><span>Exposure</span><strong>${Number(route.risk_score).toFixed(0)}</strong><small>${
              route.traffic_level
            } traffic · ${route.traffic_source}</small></div>
          </div>
          ${hotspotChips(route)}
          <p class="route-note">${A.esc(route.note || "")}${
            route.time_penalty ? ` · ${route.time_penalty} min ranking penalty vs fastest` : ""
          }</p>
          <div class="route-foot">
            <button class="btn small" type="button" data-map="${route.id}">Show on map</button>
            <button class="btn small ghost" type="button" data-copy="${route.id}">Copy summary &amp; link</button>
            <a class="btn small ghost" href="https://wa.me/?text=${encodeURIComponent(
              shareText + " " + shareUrl
            )}" target="_blank" rel="noopener">WhatsApp</a>
            <a class="btn small ghost" href="sms:?&body=${encodeURIComponent(shareText)}">SMS</a>
          </div>
        </article>`;
      })
      .join("");

    container.innerHTML =
      summary +
      cards +
      `<p class="muted small">${A.esc(data.note || "")} Rainfall ${A.timeAgo(
        rainfall.updated_at
      )} · ${data.rainfall.stale ? "cached data" : "fresh"}.</p>`;
  }

  function showRouteOnMap(routeId) {
    if (!routes) return;
    const route = routes.routes.find((item) => item.id === routeId) || routes.routes[0];
    if (!route) return;
    selectedRoute = route.id;
    openCitizenMap();
    A.drawRoute("citizen", route, {
      others: routes.routes,
      from: routes.from.name,
      to: routes.to.name,
    });
    const card = $(`#citizen-map-card`);
    card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function openCitizenMap() {
    const card = $("#citizen-map-card");
    const button = $("#toggle-citizen-map");
    card.hidden = false;
    button.setAttribute("aria-expanded", "true");
    button.textContent = "Hide Map";
    const map = A.ensureMap("citizen");
    if (map) setTimeout(() => map.invalidateSize(), 160);
  }

  function toggleCitizenMap() {
    const card = $("#citizen-map-card");
    const button = $("#toggle-citizen-map");
    if (card.hidden) {
      openCitizenMap();
      if (routes) A.drawRoute("citizen", routes.routes.find((r) => r.id === selectedRoute) || routes.routes[0], {
        others: routes.routes,
        from: routes.from.name,
        to: routes.to.name,
      });
    } else {
      card.hidden = true;
      button.setAttribute("aria-expanded", "false");
      button.textContent = "Show Map";
    }
  }

  async function copyShare(routeId) {
    if (!routes) return;
    const route = routes.routes.find((item) => item.id === routeId);
    if (!route) return;
    const summary =
      `${routes.from.name} → ${routes.to.name}: ${route.distance_km} km, ~${route.eta_min} min, ` +
      `flood risk ${route.risk_label} (${route.risk_score}/100).` +
      (route.hotspots.length ? ` Hotspots: ${route.hotspots.map((spot) => spot.name).join(", ")}.` : "");
    const url = `${window.location.origin}/?from=${encodeURIComponent(
      routes.from.name
    )}&to=${encodeURIComponent(routes.to.name)}&route=${route.id}`;
    const text = `${summary} ${url}`;
    try {
      await navigator.clipboard.writeText(text);
      A.toast("Route summary and link copied", "ok");
    } catch (error) {
      window.prompt("Copy this route summary", text);
    }
  }

  /* ----------------------------------------------------------- official mode */
  function setMode(next) {
    mode = next;
    $$(".seg").forEach((button) => {
      const active = button.dataset.mode === next;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    $("#citizen-view").hidden = next !== "citizen";
    $("#official-view").hidden = next !== "official";

    if (next === "official") {
      const map = A.ensureMap("official");
      if (map) setTimeout(() => map.invalidateSize(), 160);
      ensureOfficialLayers();
      if (st.status) renderOfficial(st.status);
      loadFeed();
    } else if (st.maps.citizen) {
      setTimeout(() => st.maps.citizen.invalidateSize(), 120);
    }
  }

  function ensureOfficialLayers() {
    const map = A.ensureMap("official");
    if (!map || typeof window.L === "undefined") return null;
    if (!officialLayers) {
      officialLayers = {
        wards: window.L.layerGroup().addTo(map),
        hotspots: window.L.layerGroup().addTo(map),
        rain: window.L.layerGroup().addTo(map),
        history: window.L.layerGroup().addTo(map),
      };
      applyLayerVisibility();
    }
    return officialLayers;
  }

  function applyLayerVisibility() {
    const map = st.maps.official;
    if (!map || !officialLayers) return;
    const pairs = [
      ["wards", "#layer-wards"],
      ["hotspots", "#layer-hotspots"],
      ["rain", "#layer-rain"],
      ["history", "#layer-history"],
    ];
    pairs.forEach(([key, selector]) => {
      const checkbox = $(selector);
      if (!checkbox) return;
      if (checkbox.checked) map.addLayer(officialLayers[key]);
      else map.removeLayer(officialLayers[key]);
    });
  }

  function renderOfficial(status) {
    if (!status || mode !== "official") return;
    renderZoneList(status.zones || []);
    renderFeed();
    drawOfficialLayers(status);
    if (!sliderTouched) {
      const current = Number((status.rainfall || {}).current_mm_hr || 0);
      const value = status.demo_override_mm_hr != null ? Number(status.demo_override_mm_hr) : Math.round(current);
      $("#rain-slider").value = value;
      $("#rain-value").textContent =
        status.demo_override_mm_hr != null ? `${value.toFixed(0)} mm/hr (simulated)` : `${value.toFixed(0)} mm/hr (current)`;
    }
    const count = $("#alert-count");
    const active = (status.active_alerts || []).length;
    count.textContent = `${active} active`;
    count.className = "pill" + (active ? " alert" : "");
  }

  function renderZoneList(zones) {
    const container = $("#zone-list");
    const ordered = zones.slice().sort((a, b) => b.score - a.score);
    container.innerHTML = ordered
      .map(
        (zone) =>
          `<li data-zone="${zone.id}">
            <span class="zone-name"><i class="risk-dot" style="background:${zone.color}" aria-hidden="true"></i>${A.esc(
            zone.name
          )}</span>
            <span class="zone-score" style="color:${zone.color}">${A.esc(zone.label)} · ${Number(zone.score).toFixed(
            0
          )}</span>
          </li>`
      )
      .join("");

    container.querySelectorAll("li[data-zone]").forEach((item) => {
      item.addEventListener("click", () => {
        const zone = zones.find((entry) => entry.id === item.dataset.zone);
        if (zone && st.maps.official) st.maps.official.setView([zone.lat, zone.lon], 13);
      });
    });
  }

  function drawOfficialLayers(status) {
    const layers = ensureOfficialLayers();
    if (!layers) return;
    const L = window.L;

    layers.wards.clearLayers();
    layers.hotspots.clearLayers();
    layers.rain.clearLayers();

    (status.zones || []).forEach((zone) => {
      const ring = (zone.boundary || []).map((point) => [point[1], point[0]]);
      if (ring.length > 2) {
        L.polygon(ring, {
          color: zone.color,
          weight: 1.4,
          fillColor: zone.color,
          fillOpacity: 0.07 + Math.min(0.16, zone.score / 500),
        })
          .addTo(layers.wards)
          .bindPopup(
            `<b>${A.esc(zone.name)}</b><br>${A.esc(zone.label)} risk · ${Number(zone.score).toFixed(0)}/100<br>` +
              `Rainfall ${Number(zone.rainfall_mm_hr).toFixed(1)} mm/hr · 24 h ${Number(zone.cumulative_24h_mm).toFixed(0)} mm`
          );
      }

      const rainRadius = 900 + Math.min(3200, Number(zone.rainfall_mm_hr) * 90);
      L.circle([zone.lat, zone.lon], {
        radius: rainRadius,
        color: "#2c6fb5",
        weight: 1,
        fillColor: "#2c6fb5",
        fillOpacity: 0.06 + Math.min(0.24, Number(zone.rainfall_mm_hr) / 90),
      })
        .addTo(layers.rain)
        .bindPopup(`<b>${A.esc(zone.name)}</b><br>Rainfall ${Number(zone.rainfall_mm_hr).toFixed(1)} mm/hr`);

      (zone.hotspots || []).forEach((spot) => {
        L.circleMarker([spot.lat, spot.lon], {
          radius: 7 + Math.min(9, spot.score / 12),
          color: "#ffffff",
          weight: 2,
          fillColor: spot.color,
          fillOpacity: 0.95,
        })
          .addTo(layers.hotspots)
          .bindPopup(
            `<b>${A.esc(spot.name)}</b><br>${A.esc(spot.label)} · ${Number(spot.score).toFixed(0)}/100<br>` +
              `Ward: ${A.esc(zone.name)}`
          );
      });
    });

    applyLayerVisibility();
    if ($("#layer-history").checked && !layers.history.getLayers().length) loadHistory();
  }

  /* ---------------------------------------------------------------- history */
  async function loadHistory() {
    const layers = ensureOfficialLayers();
    if (!layers) return;
    try {
      const data = await A.api("/api/flood/history?days=30");
      layers.history.clearLayers();
      data.zones.forEach((zone) => {
        window.L.circle([zone.lat, zone.lon], {
          radius: 1100 + zone.intensity * 4600,
          color: "#6b3fa0",
          weight: 1,
          fillColor: "#7b4bb5",
          fillOpacity: 0.08 + zone.intensity * 0.3,
        })
          .addTo(layers.history)
          .bindPopup(
            `<b>${A.esc(zone.name)}</b><br>${zone.observed_high_windows} high-risk windows observed<br>` +
              `Modelled baseline: ~${zone.baseline_incidents_per_year}/year<br><small>${A.esc(zone.source)}</small>`
          );
      });
      A.noteOnMap(
        "official",
        data.evaluations
          ? `History layer: ${data.evaluations} stored risk evaluations over ${data.days} days.`
          : "History layer shows the modelled annual baseline until the server has stored evaluations."
      );
    } catch (error) {
      A.toast(error.message, "error");
    }
  }

  /* ------------------------------------------------------------------- feed */
  async function loadFeed() {
    try {
      const data = await A.api("/api/alerts?limit=10");
      feed = data.alerts || [];
      renderFeed();
    } catch (error) {
      /* feed is non-critical */
    }
  }

  function renderFeed() {
    const container = $("#alert-feed");
    if (!feed.length) {
      container.innerHTML =
        '<p class="muted small">No alerts yet. The evaluator runs every 5 minutes, and immediately when rainfall is simulated.</p>';
      return;
    }
    container.innerHTML = feed
      .slice(0, 10)
      .map((alert) => {
        const level = Number(alert.score) > 80 ? "severe" : "high";
        return `<div class="feed-item ${level}">
          <strong>${A.esc(alert.title || alert.zone_name)}</strong>
          <p>${A.esc(alert.message || "")}</p>
          <time datetime="${A.esc(alert.created_at)}">${A.timeIST(alert.created_at)}</time>
          ${
            alert.status === "acknowledged"
              ? `<div class="ack">✓ Acknowledged ${A.timeIST(alert.acknowledged_at)}${
                  alert.acknowledged_by ? " · " + A.esc(alert.acknowledged_by) : ""
                }</div>`
              : '<div class="ack" style="color:#8c1f19">● Active</div>'
          }
        </div>`;
      })
      .join("");
  }

  /* ------------------------------------------------------------ rain control */
  async function applyRain(value) {
    const label = `${Number(value).toFixed(0)} mm/hr`;
    $("#rain-value").textContent = label;
    try {
      const response = await A.api("/api/demo/rainfall", {
        method: "POST",
        body: { mm_hr: Number(value), enabled: true },
      });
      A.applyStatus(response.status);
      A.toast(`Simulating ${label} across Bengaluru`, "ok");
      loadFeed();
    } catch (error) {
      A.toast(error.message, "error");
    }
  }

  async function toggleOutage(button) {
    const enabled = button.getAttribute("aria-pressed") !== "true";
    try {
      const response = await A.api("/api/demo/outage", {
        method: "POST",
        body: { enabled },
      });
      A.applyStatus(response.status);
      button.setAttribute("aria-pressed", String(enabled));
      button.textContent = enabled ? "Restore upstream" : "Simulate upstream outage";
      A.toast(
        enabled
          ? "Upstream providers blocked — serving the last cached snapshot"
          : "Upstream providers restored",
        enabled ? "" : "ok"
      );
    } catch (error) {
      A.toast(error.message, "error");
    }
  }

  async function resetRain() {
    try {
      const response = await A.api("/api/demo/rainfall", { method: "DELETE" });
      A.applyStatus(response.status);
      sliderTouched = false;
      const outageButton = $("#simulate-outage");
      outageButton.setAttribute("aria-pressed", "false");
      outageButton.textContent = "Simulate upstream outage";
      A.toast("Returned to live/simulated weather data", "ok");
      loadFeed();
    } catch (error) {
      A.toast(error.message, "error");
    }
  }

  /* ------------------------------------------------------------ crowd report */
  function populateReportHotspots() {
    const select = $("#report-hotspot");
    const zones = (st.status && st.status.zones) || [];
    const options = ['<option value="">Another location (use the pin below)</option>'];
    zones.forEach((zone) => {
      (zone.hotspots || []).forEach((spot) => {
        options.push(
          `<option value="${spot.id}" data-lat="${spot.lat}" data-lon="${spot.lon}">${A.esc(spot.name)} — ${A.esc(
            zone.name
          )}</option>`
        );
      });
    });
    select.innerHTML = options.join("");
    select.onchange = () => {
      const option = select.options[select.selectedIndex];
      if (option && option.dataset.lat) {
        reportPin = { lat: Number(option.dataset.lat), lon: Number(option.dataset.lon) };
        $("#report-location").textContent = `Location: ${option.textContent}`;
      }
    };
  }

  async function submitReport(event) {
    event.preventDefault();
    const select = $("#report-hotspot");
    const option = select.options[select.selectedIndex];
    const fallback = st.status && st.status.zones && st.status.zones[0];
    const lat = reportPin ? reportPin.lat : option && option.dataset.lat ? Number(option.dataset.lat) : fallback ? fallback.lat : 12.9716;
    const lon = reportPin ? reportPin.lon : option && option.dataset.lon ? Number(option.dataset.lon) : fallback ? fallback.lon : 77.5946;
    const form = new FormData();
    form.append("lat", String(lat));
    form.append("lon", String(lon));
    form.append("depth_cm", $("#report-depth").value || "0");
    form.append("note", $("#report-note").value || "");
    form.append("reporter", $("#report-reporter").value || "citizen");
    if (select.value) form.append("hotspot_id", select.value);
    const photo = $("#report-photo").files[0];
    if (photo) form.append("photo", photo);

    const button = $("#report-form button[type=submit]");
    A.setBusy(button, true, "Submitting…");
    try {
      const response = await A.api("/api/flood/reports", { method: "POST", body: form });
      A.applyStatus(response.status);
      A.closeModal("report-modal");
      $("#report-form").reset();
      reportPin = null;
      $("#report-location").textContent = "Location: the selected hotspot pin";
      A.toast(response.message || "Report recorded", "ok");
      loadFeed();
    } catch (error) {
      A.toast(error.message, "error");
    } finally {
      A.setBusy(button, false);
    }
  }

  function openReport() {
    populateReportHotspots();
    A.openModal("report-modal");
  }

  /* ------------------------------------------------------------------- init */
  function init() {
    loadChips();

    $("#route-form").addEventListener("submit", (event) => {
      event.preventDefault();
      searchRoutes();
    });
    $("#toggle-citizen-map").addEventListener("click", toggleCitizenMap);
    $("#hide-citizen-map").addEventListener("click", toggleCitizenMap);
    $("#swap-places").addEventListener("click", () => {
      const from = $("#from-input");
      const to = $("#to-input");
      const value = from.value;
      from.value = to.value;
      to.value = value;
      if (routes) searchRoutes();
    });

    $("#route-chips").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-from]");
      if (!chip) return;
      $("#from-input").value = chip.dataset.from;
      $("#to-input").value = chip.dataset.to;
      searchRoutes();
    });

    $("#route-results").addEventListener("click", (event) => {
      const mapButton = event.target.closest("[data-map]");
      if (mapButton) {
        showRouteOnMap(mapButton.dataset.map);
        return;
      }
      const copyButton = event.target.closest("[data-copy]");
      if (copyButton) copyShare(copyButton.dataset.copy);
    });

    $$(".seg").forEach((button) => {
      button.addEventListener("click", () => setMode(button.dataset.mode));
    });

    $$(".layer-toggles input").forEach((checkbox) => {
      checkbox.addEventListener("change", () => {
        ensureOfficialLayers();
        applyLayerVisibility();
        if (checkbox.id === "layer-history" && checkbox.checked) loadHistory();
      });
    });

    const slider = $("#rain-slider");
    slider.addEventListener("input", () => {
      sliderTouched = true;
      $("#rain-value").textContent = `${slider.value} mm/hr`;
      clearTimeout(rainTimer);
      const value = slider.value;
      rainTimer = setTimeout(() => applyRain(value), 650);
    });
    slider.addEventListener("change", () => {
      clearTimeout(rainTimer);
      applyRain(slider.value);
    });

    $("#official-view").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-rain]");
      if (!chip) return;
      sliderTouched = true;
      slider.value = chip.dataset.rain;
      applyRain(chip.dataset.rain);
    });
    $("#reset-rain").addEventListener("click", resetRain);
    $("#simulate-outage").addEventListener("click", (event) => toggleOutage(event.currentTarget));

    $("#toggle-zone-list").addEventListener("click", (event) => {
      const button = event.currentTarget;
      const list = $("#zone-list");
      const collapsed = list.hidden;
      list.hidden = !collapsed;
      button.textContent = collapsed ? "Collapse" : "Expand";
      button.setAttribute("aria-expanded", String(collapsed));
    });

    $("#open-report").addEventListener("click", openReport);
    $("#report-form").addEventListener("submit", submitReport);
    $("#use-my-location").addEventListener("click", () => {
      if (!navigator.geolocation) {
        A.toast("This browser cannot read your location.", "error");
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (position) => {
          reportPin = { lat: position.coords.latitude, lon: position.coords.longitude };
          $("#report-location").textContent = `Location: your device (${reportPin.lat.toFixed(
            4
          )}, ${reportPin.lon.toFixed(4)})`;
          A.toast("Using your current location", "ok");
        },
        () => A.toast("Location permission denied. Pick a hotspot instead.", "error"),
        { timeout: 8000 }
      );
    });

    document.addEventListener("aq:status", (event) => {
      if (mode === "official") renderOfficial(event.detail);
    });
    document.addEventListener("aq:alert", (event) => {
      const alert = event.detail;
      if (!feed.some((item) => item.id === alert.id)) {
        feed.unshift(alert);
        renderFeed();
      }
    });
    document.addEventListener("aq:alert-ack", (event) => {
      const alert = event.detail;
      feed = feed.map((item) => (item.id === alert.id ? alert : item));
      renderFeed();
    });

    if (st.status) renderOfficial(st.status);
  }

  A.flood = { init, searchRoutes, setMode };
})();
