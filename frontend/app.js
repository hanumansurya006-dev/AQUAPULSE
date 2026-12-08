/* AquaPulse-BLR — core dashboard
   Shared helpers plus the pieces that are not specific to one tab:
   status strip, tabs, geocoding autocomplete, voice input, maps, live alerts,
   the red-alert modal with an alarm, and the printable official order. */
(function () {
  "use strict";

  const state = {
    meta: null,
    status: null,
    places: null,
    ws: null,
    wsRetry: null,
    pollTimer: null,
    maps: {},
    layers: {},
    muted: false,
    alarmTimer: null,
    alarmStopped: true,
    audioCtx: null,
    currentAlert: null,
    alertsSeen: new Set(),
    voice: { recognition: null, button: null },
    lastFocus: null,
  };

  const RISK = {
    low: { label: "Low", color: "#18855f", icon: "✓", cls: "risk-low" },
    moderate: { label: "Moderate", color: "#c98a00", icon: "!", cls: "risk-moderate" },
    high: { label: "High", color: "#d05a12", icon: "▲", cls: "risk-high" },
    severe: { label: "Severe", color: "#b3261e", icon: "✕", cls: "risk-severe" },
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (value) =>
    String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  function riskMeta(level) {
    return RISK[level] || RISK.low;
  }

  /* ------------------------------------------------------------------ HTTP */
  async function api(path, options = {}) {
    const config = Object.assign({ headers: {} }, options);
    if (config.body && !(config.body instanceof FormData)) {
      config.headers["Content-Type"] = "application/json";
      config.body = typeof config.body === "string" ? config.body : JSON.stringify(config.body);
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 25000);
    config.signal = controller.signal;
    let response;
    try {
      response = await fetch(path, config);
    } catch (error) {
      clearTimeout(timer);
      throw new Error(
        error.name === "AbortError"
          ? "The request timed out. Check the connection and try again."
          : "Cannot reach the AquaPulse API. Is the server running?"
      );
    }
    clearTimeout(timer);
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!response.ok) {
      const detail = payload && (payload.detail || payload.message);
      const message = typeof detail === "string" ? detail : `Request failed (${response.status})`;
      const failure = new Error(message);
      failure.status = response.status;
      throw failure;
    }
    return payload;
  }

  /* -------------------------------------------------------------- utilities */
  let toastTimer = null;
  function toast(message, kind = "", ms = 3600) {
    const node = $("#toast");
    node.textContent = message;
    node.className = "toast" + (kind ? " " + kind : "");
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      node.hidden = true;
    }, ms);
  }

  function timeAgo(iso) {
    if (!iso) return "no data";
    const stamp = Date.parse(iso);
    if (Number.isNaN(stamp)) return "unknown";
    const seconds = Math.max(0, (Date.now() - stamp) / 1000);
    if (seconds < 45) return "just now";
    if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
    if (seconds < 86400) return `${(seconds / 3600).toFixed(1)} h ago`;
    return `${Math.round(seconds / 86400)} d ago`;
  }

  function timeIST(iso) {
    if (!iso) return "—";
    const stamp = Date.parse(iso);
    if (Number.isNaN(stamp)) return iso;
    return new Date(stamp).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }) + " IST";
  }

  function clockIST(minutes = 0) {
    return new Date(Date.now() + minutes * 60000).toLocaleTimeString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  }

  function setBusy(button, busy, label) {
    if (!button) return;
    if (busy) {
      button.dataset.idleLabel = button.textContent;
      button.disabled = true;
      button.textContent = label || "Working…";
    } else {
      button.disabled = false;
      if (button.dataset.idleLabel) button.textContent = button.dataset.idleLabel;
    }
  }

  function callout(targetId, message, kind = "") {
    const node = $(targetId);
    if (!node) return;
    node.className = "callout" + (kind ? " " + kind : "");
    node.innerHTML = message;
    node.hidden = false;
  }

  function hideCallout(targetId) {
    const node = $(targetId);
    if (node) node.hidden = true;
  }

  /* ------------------------------------------------------------ status strip */
  function applyStatus(status) {
    if (!status) return;
    state.status = status;
    renderStatusStrip(status);
    document.dispatchEvent(new CustomEvent("aq:status", { detail: status }));
  }

  function renderStatusStrip(status) {
    const rain = status.rainfall || {};
    const rainValue = Number(rain.current_mm_hr || 0);
    $("#status-rain").textContent = `${rainValue.toFixed(1)} mm/hr`;
    $("#status-rain-note").textContent =
      `${rain.condition || "—"} · ${Number(rain.cumulative_24h_mm || 0).toFixed(0)} mm / 24 h`;

    const city = status.city_risk || {};
    $("#status-risk-dot").style.background = city.color || "#9fb6bd";
    $("#status-risk-label").textContent = `${city.label || "—"} · ${city.score != null ? Number(city.score).toFixed(0) : "—"}/100`;
    $("#status-risk-note").textContent = city.worst_zone ? `Worst: ${city.worst_zone}` : "";

    $("#status-fresh").textContent = timeAgo(status.updated_at);
    $("#status-source").textContent = sourceLabel(status);
    $("#stale-badge").hidden = !status.stale;

    const badge = $("#mode-badge");
    const mode = status.mode || "simulated";
    badge.textContent =
      mode === "demo-override"
        ? `Demo override · ${Number(status.demo_override_mm_hr || 0).toFixed(0)} mm/hr`
        : mode === "live"
        ? "Live data"
        : mode === "simulated"
        ? "Simulated data"
        : "Offline";
    badge.classList.toggle("is-demo", mode === "demo-override" || mode === "simulated");
  }

  function sourceLabel(status) {
    const map = {
      live: "Live OpenWeatherMap",
      "demo-override": "Demo rainfall override",
      simulated: "Simulated rainfall",
      "stale-cache": "Cached data",
      unavailable: "No upstream data",
    };
    return map[status.source] || String(status.source || "");
  }

  async function refreshStatus() {
    try {
      const status = await api("/api/flood/status");
      applyStatus(status);
      return status;
    } catch (error) {
      toast(error.message, "error");
      return null;
    }
  }

  /* ------------------------------------------------------------------- tabs */
  function activateTab(name, focusPanel = false) {
    const flood = name === "flood";
    $("#tab-flood").classList.toggle("is-active", flood);
    $("#tab-traffic").classList.toggle("is-active", !flood);
    $("#tab-flood").setAttribute("aria-selected", String(flood));
    $("#tab-traffic").setAttribute("aria-selected", String(!flood));
    $("#tab-flood").tabIndex = flood ? 0 : -1;
    $("#tab-traffic").tabIndex = flood ? -1 : 0;
    $("#panel-flood").hidden = !flood;
    $("#panel-traffic").hidden = flood;
    if (focusPanel) {
      const panel = flood ? $("#panel-flood") : $("#panel-traffic");
      panel.focus({ preventScroll: true });
    }
    if (!flood && state.maps.transit) setTimeout(() => state.maps.transit.invalidateSize(), 150);
    if (flood && state.maps.citizen) setTimeout(() => state.maps.citizen.invalidateSize(), 150);
  }

  /* --------------------------------------------------- geocoding suggestions */
  function setupAutocomplete(inputId, boxId) {
    const input = $("#" + inputId);
    const box = $("#" + boxId);
    if (!input || !box) return;
    let timer = null;
    let requestId = 0;

    const close = () => {
      box.hidden = true;
      box.innerHTML = "";
    };

    input.addEventListener("input", () => {
      clearTimeout(timer);
      const query = input.value.trim();
      if (query.length < 2) {
        close();
        return;
      }
      timer = setTimeout(async () => {
        const current = ++requestId;
        try {
          const data = await api(`/api/geocode?q=${encodeURIComponent(query)}&lang=${encodeURIComponent(voiceCode())}`);
          if (current !== requestId) return;
          if (!data.results || !data.results.length) {
            box.innerHTML = `<div class="empty">No Bengaluru match. Try a landmark such as Hebbal or Silk Board.</div>`;
            box.hidden = false;
            return;
          }
          box.innerHTML = data.results
            .slice(0, 5)
            .map(
              (place, index) =>
                `<button type="button" data-index="${index}" role="option">` +
                `<span>${esc(place.name)}</span><span class="area">${esc(place.area || "")}</span></button>`
            )
            .join("");
          box.dataset.results = JSON.stringify(data.results.slice(0, 5));
          box.hidden = false;
          $$("button", box).forEach((button) => {
            button.addEventListener("click", () => {
              const results = JSON.parse(box.dataset.results || "[]");
              const place = results[Number(button.dataset.index)];
              input.value = place.name;
              close();
              input.dispatchEvent(new Event("change", { bubbles: true }));
            });
          });
        } catch (error) {
          close();
        }
      }, 320);
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
      if (event.key === "ArrowDown" && !box.hidden) {
        const first = $("button", box);
        if (first) {
          event.preventDefault();
          first.focus();
        }
      }
    });

    document.addEventListener("click", (event) => {
      if (!box.contains(event.target) && event.target !== input) close();
    });
  }

  /* ------------------------------------------------------------------ voice */
  function activeLangSelect() {
    const trafficVisible = !$("#panel-traffic").hidden;
    return trafficVisible ? $("#voice-lang-transit") : $("#voice-lang");
  }

  function voiceCode() {
    const select = activeLangSelect();
    const option = select && select.options[select.selectedIndex];
    return (option && option.dataset.code) || "en";
  }

  function voiceSupported() {
    return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
  }

  function setupVoice() {
    $$(".mic").forEach((button) => {
      button.addEventListener("click", () => startVoice(button));
      if (!voiceSupported()) button.title = "Voice input is not supported in this browser";
    });
    if (!voiceSupported()) {
      const help = $("#voice-help");
      if (help) {
        help.textContent =
          "This browser has no SpeechRecognition support. Type your place, or use Chrome for Kannada, Hindi, Tamil and Telugu voice input.";
      }
    }
  }

  function startVoice(button) {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      toast("Voice input is not supported in this browser. Please type instead.", "error");
      return;
    }
    if (state.voice.recognition) {
      try {
        state.voice.recognition.abort();
      } catch (error) {
        /* ignore */
      }
    }
    const input = $("#" + button.dataset.target);
    if (!input) return;
    const select = activeLangSelect();
    const recognition = new Recognition();
    recognition.lang = (select && select.value) || "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    state.voice = { recognition, button };
    button.classList.add("is-listening");
    button.setAttribute("aria-pressed", "true");
    toast(`Listening in ${recognition.lang}…`);

    recognition.onresult = async (event) => {
      let transcript = "";
      let isFinal = false;
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        transcript += event.results[i][0].transcript;
        isFinal = isFinal || event.results[i].isFinal;
      }
      if (transcript) input.value = transcript.trim();
      if (!isFinal) return;

      input.dispatchEvent(new Event("change", { bubbles: true }));
      const spoken = input.value.trim();
      if (!spoken) return;
      try {
        const lang = (recognition.lang || "en-IN").split("-")[0];
        const data = await api(
          `/api/geocode?q=${encodeURIComponent(spoken)}&lang=${encodeURIComponent(lang)}`
        );
        if (data.results && data.results.length) {
          input.value = data.results[0].name;
          toast(`Heard “${spoken}” → ${data.results[0].name}`, "ok");
        } else {
          toast(`Heard “${spoken}” but found no Bengaluru match. Try another landmark.`, "error");
        }
      } catch (error) {
        toast(`Heard “${spoken}”. The geocoder is unreachable; you can still search.`, "");
      }
    };

    recognition.onerror = (event) => {
      const messages = {
        "not-allowed": "Microphone permission was blocked. Allow it in the browser and try again.",
        "no-speech": "No speech heard. Try again a little closer to the microphone.",
        network: "Speech recognition needs a network connection.",
        "audio-capture": "No microphone was found.",
      };
      toast(messages[event.error] || `Voice input failed (${event.error}).`, "error");
      cleanupVoice();
    };

    recognition.onend = () => cleanupVoice();

    try {
      recognition.start();
    } catch (error) {
      toast("Could not start the microphone. Type instead.", "error");
      cleanupVoice();
    }

    function cleanupVoice() {
      button.classList.remove("is-listening");
      button.setAttribute("aria-pressed", "false");
      if (state.voice.recognition === recognition) state.voice = { recognition: null, button: null };
    }
  }

  /* ------------------------------------------------------------------- maps */
  function ensureMap(key) {
    const container = document.getElementById(key + "-map");
    if (!container) return null;
    if (typeof window.L === "undefined") {
      if (!container.dataset.fallback) {
        container.dataset.fallback = "1";
        container.innerHTML =
          '<div class="map-unavailable"><div><strong>Map library could not load.</strong><br>' +
          "An internet connection is needed for the Leaflet basemap. Route and risk data still work.</div></div>";
      }
      return null;
    }
    if (state.maps[key]) {
      state.maps[key].invalidateSize();
      return state.maps[key];
    }
    const map = window.L.map(container, { scrollWheelZoom: false, zoomControl: true }).setView(
      [12.9716, 77.5946],
      11
    );
    const tiles = window.L
      .tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors",
      })
      .addTo(map);
    tiles.on("tileerror", () => {
      noteOnMap(key, "Basemap tiles are unavailable (offline). Shapes below are still live data.");
    });
    state.maps[key] = map;
    state.layers[key] = window.L.layerGroup().addTo(map);
    setTimeout(() => map.invalidateSize(), 140);
    return map;
  }

  function noteOnMap(key, text) {
    const card = document.getElementById(key + "-map")?.closest(".map-card");
    if (!card) return;
    let note = card.querySelector(".map-note");
    if (!note) {
      note = document.createElement("p");
      note.className = "map-note";
      card.appendChild(note);
    }
    note.textContent = text;
  }

  function layer(key) {
    if (!state.layers[key]) ensureMap(key);
    return state.layers[key] || null;
  }

  function clearLayer(key) {
    const group = layer(key);
    if (group) group.clearLayers();
    return group;
  }

  function drawRoute(mapKey, route, options = {}) {
    const map = ensureMap(mapKey);
    if (!map || !route) return;
    const group = clearLayer(mapKey);
    const coordinates = (route.geometry && route.geometry.coordinates) || [];
    if (coordinates.length < 2) return;
    const latlngs = coordinates.map((pair) => [pair[1], pair[0]]);

    const meta = riskMeta(route.risk_level);
    if (options.others) {
      options.others
        .filter((other) => other.id !== route.id)
        .forEach((other) => {
          const otherLine = ((other.geometry && other.geometry.coordinates) || []).map((p) => [p[1], p[0]]);
          if (otherLine.length > 1) {
            window.L.polyline(otherLine, { color: "#8fa3ab", weight: 3, opacity: 0.55, dashArray: "6 7" }).addTo(group);
          }
        });
    }

    const line = window.L.polyline(latlngs, {
      color: meta.color,
      weight: 6,
      opacity: 0.92,
      lineJoin: "round",
    }).addTo(group);

    const start = latlngs[0];
    const end = latlngs[latlngs.length - 1];
    window.L.circleMarker(start, { radius: 7, color: "#0b4a5c", fillColor: "#ffffff", fillOpacity: 1, weight: 3 })
      .addTo(group)
      .bindPopup(`<b>From</b><br>${esc(options.from || "")}`);
    window.L.circleMarker(end, { radius: 7, color: "#0b4a5c", fillColor: "#8fd8e4", fillOpacity: 1, weight: 3 })
      .addTo(group)
      .bindPopup(`<b>To</b><br>${esc(options.to || "")}`);

    (route.hotspots || []).forEach((spot) => {
      const color = riskMeta(spot.risk_score > 80 ? "severe" : spot.risk_score > 60 ? "high" : spot.risk_score >= 30 ? "moderate" : "low").color;
      window.L.circleMarker([spot.lat, spot.lon], {
        radius: 7 + Math.min(9, spot.risk_score / 12),
        color: "#ffffff",
        weight: 2,
        fillColor: color,
        fillOpacity: 0.9,
      })
        .addTo(group)
        .bindPopup(
          `<b>${esc(spot.name)}</b><br>Risk ${Number(spot.risk_score).toFixed(0)}/100 · ${esc(
            spot.risk_label
          )}<br><span>${Number(spot.distance_m).toFixed(0)} m from this route</span>`
        );
    });

    map.fitBounds(line.getBounds(), { padding: [28, 28] });
    setTimeout(() => map.invalidateSize(), 120);
    if (route.source === "estimated") {
      noteOnMap(mapKey, "Route geometry is an offline corridor estimate because OSRM was unreachable.");
    }
  }

  /* ---------------------------------------------------------------- modals */
  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    state.lastFocus = document.activeElement;
    modal.hidden = false;
    const focusable = modal.querySelector("button, input, select, textarea, [tabindex]");
    if (focusable) setTimeout(() => focusable.focus(), 60);
  }

  function closeModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.hidden = true;
    if (state.lastFocus && typeof state.lastFocus.focus === "function") {
      state.lastFocus.focus();
    }
  }

  /* ------------------------------------------------------------------ alarm */
  function audioContext() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!state.audioCtx) state.audioCtx = new Ctx();
    if (state.audioCtx.state === "suspended") state.audioCtx.resume().catch(() => {});
    return state.audioCtx;
  }

  function startAlarm() {
    if (state.muted) return;
    stopAlarm();
    const ctx = audioContext();
    if (!ctx) return;
    state.alarmStopped = false;

    const beep = () => {
      if (state.alarmStopped) return;
      [0, 0.42].forEach((offset, index) => {
        const oscillator = ctx.createOscillator();
        const gain = ctx.createGain();
        oscillator.type = "square";
        oscillator.frequency.value = index === 0 ? 880 : 660;
        const at = ctx.currentTime + offset;
        gain.gain.setValueAtTime(0.0001, at);
        gain.gain.exponentialRampToValueAtTime(0.16, at + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.38);
        oscillator.connect(gain);
        gain.connect(ctx.destination);
        oscillator.start(at);
        oscillator.stop(at + 0.4);
      });
    };

    beep();
    state.alarmTimer = setInterval(beep, 1500);
  }

  function stopAlarm() {
    state.alarmStopped = true;
    if (state.alarmTimer) {
      clearInterval(state.alarmTimer);
      state.alarmTimer = null;
    }
  }

  /* ---------------------------------------------------------------- alerts */
  function alertLevel(alert) {
    const score = Number(alert.score || 0);
    return score > 80 ? "severe" : score > 60 ? "high" : "moderate";
  }

  function showAlertModal(alert, status) {
    state.currentAlert = alert;
    const meta = riskMeta(alertLevel(alert));
    const active = (status && status.active_alerts) || [];
    const others = active.filter((item) => item.id !== alert.id);
    const modalWasOpen = !$("#alert-modal").hidden;

    $("#alert-title").textContent = active.length > 1
      ? `Red alert · ${active.length} wards affected`
      : alert.title || `Red alert · ${alert.zone_name}`;
    $("#alert-message").textContent =
      active.length > 1
        ? `${alert.zone_name} and ${active.length - 1} other ward(s) crossed the red threshold. ` +
          "Worst-affected hotspots and the recommended action are listed below."
        : alert.message || "Flood risk crossed the red threshold.";
    const zoneList = $("#alert-zones");
    const zones = [];
    const seen = new Set();
    [alert, ...others].forEach((item) => {
      (item.hotspots || []).slice(0, 4).forEach((spot) => {
        const key = spot.id || spot.name;
        if (seen.has(key)) return;
        seen.add(key);
        zones.push(
          `<li><span>${esc(spot.name)} <small>· ${esc(item.zone_name)}</small></span>` +
            `<span><b>${Number(spot.score).toFixed(0)}</b>/100</span></li>`
        );
      });
    });
    if (alert.action) {
      zones.push(`<li><span>${esc(alert.action)}</span></li>`);
    }
    zoneList.innerHTML = zones.join("");
    $("#alert-audit").textContent =
      `Issued ${timeIST(alert.created_at)} · ${esc(alert.zone_name)} · ${meta.label} risk` +
      (status && status.alerts_active ? ` · ${status.alerts_active} active alert(s)` : "");
    $("#alert-modal").dataset.alertId = alert.id;
    state.modalAlertIds = Array.from(new Set([alert.id, ...active.map((item) => item.id)]));
    $("#ack-alert").textContent =
      state.modalAlertIds.length > 1 ? `Acknowledge all (${state.modalAlertIds.length})` : "Acknowledge";
    $("#mute-alarm").textContent = state.muted ? "Unmute alarm" : "Mute alarm";
    $("#mute-alarm").setAttribute("aria-pressed", String(state.muted));
    if (!modalWasOpen) {
      openModal("alert-modal");
      startAlarm();
    }
    if (window.Notification && Notification.permission === "granted") {
      try {
        new Notification(alert.title || "AquaPulse red alert", {
          body: alert.message || alert.zone_name,
          tag: "aquapulse-" + alert.id,
        });
      } catch (error) {
        /* ignore */
      }
    }
  }

  async function acknowledgeCurrentAlert() {
    const modal = $("#alert-modal");
    const ids = (state.modalAlertIds && state.modalAlertIds.length
      ? state.modalAlertIds
      : [Number(modal.dataset.alertId)]
    ).filter(Boolean);
    if (!ids.length) {
      closeModal("alert-modal");
      stopAlarm();
      return;
    }
    const button = $("#ack-alert");
    setBusy(button, true, "Acknowledging…");
    try {
      let latest = null;
      for (const alertId of ids) {
        const response = await api(`/api/alerts/${alertId}/ack`, {
          method: "POST",
          body: { acknowledged_by: "Duty Officer (dashboard)" },
        });
        latest = response.alert;
        document.dispatchEvent(new CustomEvent("aq:alert-ack", { detail: response.alert }));
      }
      closeModal("alert-modal");
      stopAlarm();
      state.modalAlertIds = [];
      toast(
        `${ids.length} alert${ids.length > 1 ? "s" : ""} acknowledged at ${timeIST(
          latest && latest.acknowledged_at
        )}`,
        "ok"
      );
      refreshStatus();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  function connectAlerts() {
    if (state.wsRetry) clearTimeout(state.wsRetry);
    try {
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(`${protocol}//${window.location.host}/ws/alerts`);
      state.ws = socket;

      socket.addEventListener("message", (event) => {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch (error) {
          return;
        }
        if (message.type === "hello" || message.type === "risk_update") {
          applyStatus(message.status);
        }
        if (message.type === "alert" && message.alert) {
          document.dispatchEvent(new CustomEvent("aq:alert", { detail: message.alert }));
          if (message.status) applyStatus(message.status);
          if (message.alert.status === "active" && !state.alertsSeen.has(message.alert.id)) {
            state.alertsSeen.add(message.alert.id);
            showAlertModal(message.alert, message.status);
          }
        }
        if (message.type === "ack" && message.alert) {
          document.dispatchEvent(new CustomEvent("aq:alert-ack", { detail: message.alert }));
        }
      });

      socket.addEventListener("close", () => {
        state.ws = null;
        startPollingFallback();
        state.wsRetry = setTimeout(connectAlerts, 6000);
      });

      socket.addEventListener("error", () => {
        try {
          socket.close();
        } catch (error) {
          /* ignore */
        }
      });
    } catch (error) {
      startPollingFallback();
    }
  }

  function startPollingFallback() {
    if (state.pollTimer) return;
    state.pollTimer = setInterval(refreshStatus, 20000);
  }

  /* ----------------------------------------------------------------- orders */
  function orderMapSvg(snapshot) {
    const bbox = (snapshot && snapshot.bbox) || [77.45, 12.8, 77.8, 13.14];
    const width = 640;
    const height = 280;
    const pad = 16;
    const spanX = Math.max(bbox[2] - bbox[0], 0.01);
    const spanY = Math.max(bbox[3] - bbox[1], 0.01);
    const sx = (lon) => pad + ((lon - bbox[0]) / spanX) * (width - 2 * pad);
    const sy = (lat) => height - pad - ((lat - bbox[1]) / spanY) * (height - 2 * pad);
    const polygon = (ring, fill, stroke, opacity, dash) => {
      const points = (ring || []).map((pair) => `${sx(pair[0]).toFixed(1)},${sy(pair[1]).toFixed(1)}`).join(" ");
      return `<polygon points="${points}" fill="${fill}" stroke="${stroke}" stroke-width="1.2" fill-opacity="${opacity}"${dash ? ' stroke-dasharray="3 3"' : ""} />`;
    };

    const allZones = (snapshot && snapshot.all_zones) || [];
    const affected = (snapshot && snapshot.zones) || [];
    const hotspots = (snapshot && snapshot.hotspots) || [];

    const shapes = [];
    allZones.forEach((zone) => shapes.push(polygon(zone.boundary, "#eef1f3", "#c3ccd1", 0.9, true)));
    affected.forEach((zone) => shapes.push(polygon(zone.boundary, zone.color, zone.color, 0.22)));
    affected.forEach((zone) => {
      const ring = zone.boundary || [];
      if (!ring.length) return;
      const lon = ring.reduce((sum, p) => sum + p[0], 0) / ring.length;
      const lat = ring.reduce((sum, p) => sum + p[1], 0) / ring.length;
      shapes.push(
        `<text x="${sx(lon).toFixed(1)}" y="${sy(lat).toFixed(1)}" font-size="8" text-anchor="middle" fill="#33474f" font-family="Arial, sans-serif">${esc(
          zone.name.replace(/\s*\(.*?\)\s*/g, "").slice(0, 22)
        )}</text>`
      );
    });
    hotspots.forEach((spot) => {
      shapes.push(
        `<circle cx="${sx(spot.lon).toFixed(1)}" cy="${sy(spot.lat).toFixed(1)}" r="4.2" fill="${spot.color}" stroke="#fff" stroke-width="1.2" />`
      );
    });

    const legend = [
      ["#b3261e", "Severe"],
      ["#d05a12", "High"],
      ["#c98a00", "Moderate"],
      ["#18855f", "Low"],
    ]
      .map(
        ([color, label], index) =>
          `<g transform="translate(${width - 108}, ${18 + index * 13})"><rect width="8" height="8" fill="${color}" rx="1"/><text x="12" y="7.5" font-size="8" font-family="Arial, sans-serif" fill="#333">${label}</text></g>`
      )
      .join("");

    return (
      `<svg class="order-map" viewBox="0 0 ${width} ${height}" role="img" aria-label="Map of affected wards and flood hotspots">` +
      `<rect width="${width}" height="${height}" fill="#f7fafb" />` +
      shapes.join("") +
      legend +
      `<text x="8" y="${height - 5}" font-size="7" font-family="Arial, sans-serif" fill="#666">Approximate ward outlines · not a surveyed boundary</text>` +
      `</svg>`
    );
  }

  function renderOrder(order) {
    const areas = order.areas || [];
    const snapshot = order.map_snapshot || {};
    const reference = (order.alert_ids || []).length ? order.alert_ids.join(", ") : "Automatic evaluator";
    const rows = areas
      .map(
        (area) =>
          `<tr><td>${esc(area.name)}</td><td>${Number(area.score).toFixed(0)} / 100</td><td>${esc(
            area.label
          )}</td><td>${esc((area.hotspots || []).join(", ") || "Ward-wide ponding")}</td></tr>`
      )
      .join("");

    $("#order-sheet").innerHTML = `
      <h1>GREATER BENGALURU MUNICIPAL CORPORATION</h1>
      <p class="subhead">Storm Water Drain Department · Emergency Flood Advisory Order</p>
      <div class="rule"></div>
      <div class="meta">
        <div><b>Order No.:</b> ${esc(order.order_no)}</div>
        <div><b>Date &amp; time:</b> ${esc(timeIST(order.issued_at))}</div>
        <div><b>Issuing authority:</b> ${esc(order.authority)}</div>
        <div><b>Signed by:</b> ${esc(order.officer || "Chief Engineer (SWD)")}</div>
        <div><b>Risk level:</b> ${esc(order.risk_level)}</div>
        <div><b>Alert reference:</b> ${esc(reference)}</div>
      </div>

      <h2>1. Affected wards and hotspots</h2>
      <table>
        <thead><tr><th style="width:31%">Ward</th><th style="width:15%">Risk index</th><th style="width:14%">Level</th><th>Critical hotspots</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="4">No ward currently above Moderate risk.</td></tr>'}</tbody>
      </table>

      <h2>2. Rainfall basis</h2>
      <p>Current city rainfall <b>${Number(snapshot.rainfall_mm_hr || 0).toFixed(1)} mm/hr</b>,
         forecast/observed 24-hour accumulation <b>${Number(snapshot.cumulative_24h_mm || 0).toFixed(0)} mm</b>.
         Snapshot captured ${esc(timeIST(snapshot.captured_at))}. The risk index is a modelled
         decision-support value, not a measurement of standing water.</p>

      <h2>3. Directives</h2>
      <ol>${(order.directives || []).map((line) => `<li>${esc(line)}</li>`).join("")}</ol>

      <h2>4. Area map</h2>
      ${orderMapSvg(snapshot)}

      <div class="order-sign">
        <div><div class="line">Prepared by: Zonal Control Room</div></div>
        <div><div class="line">${esc(order.officer || "Chief Engineer (SWD)")}<br>Signature &amp; seal</div></div>
      </div>
      <div class="order-stamp">ISSUED</div>
      <p class="order-foot">This order is valid only when signed by the authorised officer. Generated by
         AquaPulse-BLR at ${esc(timeIST(order.created_at))}. Modelled values: verify on site before
         closing roads or underpasses.</p>
    `;
    $("#order-overlay").hidden = false;
    $("#order-sheet").scrollIntoView({ block: "start" });
  }

  async function generateOrder() {
    const button = $("#generate-order");
    setBusy(button, true, "Preparing order…");
    try {
      const payload = {
        authority: $("#order-authority").value.trim(),
        officer: $("#order-officer").value.trim(),
        alert_ids: [],
      };
      if (state.currentAlert && state.currentAlert.id) payload.alert_ids = [state.currentAlert.id];
      const response = await api("/api/orders", { method: "POST", body: payload });
      renderOrder(response.order);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(button, false);
    }
  }

  /* ------------------------------------------------------------------- init */
  async function init() {
    $$(".tab").forEach((tab) => {
      tab.addEventListener("click", () => activateTab(tab.id === "tab-flood" ? "flood" : "traffic"));
      tab.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        const next = tab.id === "tab-flood" ? "traffic" : "flood";
        activateTab(next);
        $("#tab-" + next).focus();
      });
    });

    $("#refresh-status").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      setBusy(button, true, "Refreshing…");
      await refreshStatus();
      setBusy(button, false);
      toast("Status refreshed", "ok");
    });

    setupAutocomplete("from-input", "from-suggest");
    setupAutocomplete("to-input", "to-suggest");
    setupAutocomplete("pickup-input", "pickup-suggest");
    setupAutocomplete("drop-input", "drop-suggest");
    setupVoice();

    $$("[data-close-modal]").forEach((button) => {
      button.addEventListener("click", () => closeModal(button.dataset.closeModal));
    });
    $$(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("mousedown", (event) => {
        if (event.target === backdrop && backdrop.id === "report-modal") closeModal("report-modal");
      });
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      if (!$("#report-modal").hidden) closeModal("report-modal");
      if (!$("#order-overlay").hidden) $("#order-overlay").hidden = true;
      if (!$("#alert-modal").hidden) {
        closeModal("alert-modal");
        stopAlarm();
      }
    });

    $("#mute-alarm").addEventListener("click", () => {
      state.muted = !state.muted;
      $("#mute-alarm").textContent = state.muted ? "Unmute alarm" : "Mute alarm";
      $("#mute-alarm").setAttribute("aria-pressed", String(state.muted));
      if (state.muted) stopAlarm();
      else if (!$("#alert-modal").hidden) startAlarm();
      toast(state.muted ? "Alarm muted" : "Alarm unmuted", state.muted ? "" : "ok");
    });

    $("#ack-alert").addEventListener("click", acknowledgeCurrentAlert);

    $("#generate-order").addEventListener("click", generateOrder);
    $("#print-order").addEventListener("click", () => window.print());
    $("#close-order").addEventListener("click", () => {
      $("#order-overlay").hidden = true;
    });

    document.addEventListener(
      "click",
      () => {
        if (state.audioCtx && state.audioCtx.state === "suspended") state.audioCtx.resume().catch(() => {});
      },
      { once: true }
    );

    try {
      state.meta = await api("/api/meta");
    } catch (error) {
      toast(error.message, "error");
    }

    await refreshStatus();
    connectAlerts();

    if (AQ.flood && typeof AQ.flood.init === "function") AQ.flood.init();
    if (AQ.transit && typeof AQ.transit.init === "function") AQ.transit.init();

    const params = new URLSearchParams(window.location.search);
    if (params.get("from") && params.get("to")) {
      const fromInput = $("#from-input");
      const toInput = $("#to-input");
      fromInput.value = params.get("from");
      toInput.value = params.get("to");
      activateTab("flood");
      if (AQ.flood && AQ.flood.searchRoutes) AQ.flood.searchRoutes();
    }
  }

  window.AQ = {
    state,
    RISK,
    $,
    $$,
    api,
    esc,
    toast,
    timeAgo,
    timeIST,
    clockIST,
    setBusy,
    callout,
    hideCallout,
    riskMeta,
    applyStatus,
    refreshStatus,
    activateTab,
    ensureMap,
    layer,
    clearLayer,
    drawRoute,
    noteOnMap,
    openModal,
    closeModal,
    startAlarm,
    stopAlarm,
    renderOrder,
    voiceCode,
    setupAutocomplete,
    loadPlaces: async function () {
      if (!state.places) state.places = await api("/api/places/popular");
      return state.places;
    },
  };

  document.addEventListener("DOMContentLoaded", init);
})();
