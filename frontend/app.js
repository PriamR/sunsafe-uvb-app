/* ═══════════════  SunSafe — Frontend Logic  ═══════════════ */

const API = "http://127.0.0.1:8014";
const C_BURN = 60;
const K_VITD = 400;
const DAILY_VITD_TARGET = 1000;   // IU recommended daily intake target

// MED-based skin multipliers (matches backend risk_engine.py)
const SKIN_MULT = { 1: 1.0, 2: 1.25, 3: 1.75, 4: 2.25, 5: 3.0, 6: 5.0 };

/* ═════ BLE state ═════ */
let bleDevice = null;
let bleConnected = false;
let bleLiveUv = null;
let blePollTimer = null;
let bleHistory = [];           // {time, uv} array for live chart
let cumulativeBurnMinutes = 0; // minutes of sun tracked today
let cumulativeVitdIU = 0;     // IU vitamin D accumulated today
let lastBleTimestamp = null;

/* ═════ Chart instances ═════ */
let sbChart = null; // sunburn tab chart
let vdChart = null; // vitamin D tab chart
let fcChart = null; // forecast tab chart
let wrChart = null; // wearable tab chart
let homeSparkline = null; // home mini sparkline

/* ── helpers ── */
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function timeToBurn(uv, skinMult, spf = 0) {
  if (uv <= 0) return Infinity;
  const bare = (C_BURN * skinMult) / uv;
  return bare * Math.max(1, spf);
}
function vitdRate(uv, exp, skinMult, spf = 0) {
  if (uv <= 0) return 0;
  const bare = K_VITD * uv * exp * (1 / skinMult);
  return Math.max(0, bare * (1 / Math.max(1, spf)));
}
function safeWindow(burnBare) {
  return isFinite(burnBare) ? burnBare * 0.75 : Infinity;
}
function vitdInWindow(rate, window) {
  return isFinite(window) ? rate * (window / 60) : 0;
}
function confidenceLabel(std) {
  if (std == null) return "Unknown";
  if (std <= 0.75) return "High";
  if (std <= 1.5) return "Medium";
  return "Low";
}
function profileExposureLabel(exposure) {
  if (exposure <= 0.1) return "Minimal exposure";
  if (exposure <= 0.25) return "Moderate exposure";
  return "High exposure";
}
function bestWindowText(timeline) {
  if (!timeline.length) return "No useful sun window";
  const candidates = timeline.filter((point) => point.uv_index > 0 && point.uv_index <= 5.5);
  if (candidates.length) {
    return candidates.slice(0, 3).map((point) => point.local_hour_label).join(" • ");
  }
  const lowest = [...timeline].sort((a, b) => a.uv_index - b.uv_index)[0];
  return lowest ? `${lowest.local_hour_label} is gentlest` : "No useful sun window";
}
function peakWindowText(timeline) {
  if (!timeline.length) return "No meaningful UV peak today";
  const peak = [...timeline].sort((a, b) => b.uv_index - a.uv_index)[0];
  if (!peak || peak.uv_index <= 0) return "No meaningful UV peak today";
  return `${peak.local_hour_label} peaks near UV ${peak.uv_index.toFixed(1)}`;
}
function headlineForSnapshot(snapshot) {
  if (snapshot.uv <= 0) return "Low UV, low vitamin D payoff";
  if (snapshot.safeMinutes <= 10) return "High burn risk, short safe window";
  if (snapshot.vitdSafe >= 250 && snapshot.safeMinutes >= 20) return "Good day for a short vitamin D top-up";
  if (snapshot.risk === "Moderate" || snapshot.risk === "Low") return "Comfortable outdoor window today";
  return "Short exposure is better than a long one";
}
function calloutForSnapshot(snapshot) {
  if (snapshot.uv <= 0) return "Vitamin D production will be limited today.";
  if (snapshot.spf > 0) return `Use SPF ${snapshot.spf} after your short unprotected window.`;
  if (snapshot.safeMinutes >= 15 && snapshot.uv >= 3 && snapshot.uv < 6) return "Take a short walk, then protect your skin.";
  if (snapshot.safeMinutes < 10) return "Go out briefly only, then move to shade.";
  return "Plan around your safe window, not the full afternoon.";
}
function protectionText(snapshot) {
  if (snapshot.uv <= 0) return "No urgent protection needed, but vitamin D gain will be low.";
  if (snapshot.safeMinutes < 10) return "Hat, shade, and sunscreen straight away.";
  if (snapshot.spf > 0) return `SPF ${snapshot.spf} stretches burn time to about ${snapshot.burnSpf.toFixed(0)} min.`;
  if (snapshot.safeMinutes <= 25) return `Apply sunscreen after about ${snapshot.safeMinutes.toFixed(0)} min outside.`;
  return "Protection is still sensible for longer time outdoors.";
}
function buildSnapshot() {
  const uv = forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  const cloud = forecast?.pred_cloud_mean ?? conditions?.cloud_cover ?? 0;
  const temp = conditions?.temperature_2m ?? 0;
  const humidity = conditions?.relative_humidity_2m ?? 0;
  const sm = SKIN_MULT[profile.skinType] ?? 1.75;
  const burnBare = timeToBurn(uv, sm, 0);
  const burnSpf = timeToBurn(uv, sm, profile.spf);
  const vitdBare = vitdRate(uv, profile.exposure, sm, 0);
  const vitdSpf = vitdRate(uv, profile.exposure, sm, profile.spf);
  const safeMinutes = safeWindow(burnBare);
  const vitdSafe = vitdInWindow(vitdBare, safeMinutes);
  const risk = riskLabel(burnBare);
  const confidence = confidenceLabel(forecast?.pred_uv_std);

  return {
    uv,
    cloud,
    temp,
    humidity,
    burnBare,
    burnSpf,
    vitdBare,
    vitdSpf,
    safeMinutes,
    vitdSafe,
    risk,
    confidence,
    spf: profile.spf,
    headline: headlineForSnapshot({ uv, safeMinutes, vitdSafe, risk }),
    callout: calloutForSnapshot({ uv, safeMinutes, spf: profile.spf, risk }),
    protection: protectionText({ uv, safeMinutes, spf: profile.spf, burnSpf }),
  };
}
function riskLabel(mins) {
  if (!isFinite(mins)) return "None";
  if (mins <= 15) return "Extreme";
  if (mins <= 30) return "Very High";
  if (mins <= 60) return "High";
  if (mins <= 120) return "Moderate";
  return "Low";
}
function weatherIcon(uv, cloud) {
  if (cloud > 80) return "🌧️";
  if (cloud > 55) return "⛅";
  if (uv >= 8)   return "🔥";
  if (uv >= 3)   return "☀️";
  return "🌤️";
}
function shortDay(dateStr) {
  try {
    const d = new Date(dateStr + "T12:00:00");
    const today = new Date(); today.setHours(12,0,0,0);
    const diff = Math.round((d - today) / 864e5);
    if (diff === 0) return "Today";
    if (diff === 1) return "Tomorrow";
    if (diff === -1) return "Yesterday";
    return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric" });
  } catch { return dateStr; }
}
function isToday(dateStr) {
  return dateStr === new Date().toISOString().slice(0, 10);
}
async function api(path) {
  const resp = await fetch(API + path);
  if (!resp.ok) throw new Error(`${resp.status}`);
  return resp.json();
}
async function apiJson(path, method, body) {
  const resp = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw new Error(`${resp.status}`);
  return resp.json();
}

/* ── state ── */
let profile = {
  userId: "demo-user",
  timezone: "Europe/London",
  latitude: 51.5072,
  longitude: -0.1276,
  locationEnabled: false,
  locationLabel: "London",
  skinType: 3,
  exposure: 0.25,
  spf: 0,
  sensorEnabled: false,
  nightMode: false,
};

let conditions = null;   // latest-conditions response
let forecast   = null;   // forecast response
let history    = [];      // historical-daily rows
let exposureEvents = [];
let hourlyTimeline = [];
let resolvedLocationName = "London";
let sensorState = {
  sensorId: "",
  sourceFile: "",
  lastReadingUv: null,
  lastReadingAt: null,
  cumulativeVitd: 0,
  rows: [],
  rowCount: 0,
};

/* ── DOM refs ── */
const $ = (id) => document.getElementById(id);
const overlay     = $("overlay");
const sidePanel   = $("side-panel");
const btnMenu     = $("btn-menu");
const spClose     = $("sp-close");
const inpSkin     = $("inp-skin");
const inpExposure = $("inp-exposure");
const inpSpf      = $("inp-spf");
const inpNight    = $("inp-night");
const inpSensorEnabled = $("inp-sensor-enabled");
const btnSave     = $("btn-save-profile");
const btnUseLocation = $("btn-use-location");
const profileStatus = $("profile-status");
const locationStatus = $("location-status");
const btnSensorRefresh = $("btn-sensor-refresh");
const btnSensorSample = $("btn-sensor-sample");
const logMinutes = $("log-minutes");
const logSpf = $("log-spf");
const logNotes = $("log-notes");
const btnLogExposure = $("btn-log-exposure");
const logStatus = $("log-status");
function todayExposureMinutes() {
  const today = new Date().toISOString().slice(0, 10);
  return exposureEvents
    .filter((event) => String(event.event_time_utc).slice(0, 10) === today)
    .reduce((sum, event) => sum + Number(event.minutes_outdoors || 0), 0);
}
function todaySensorRows() {
  const today = new Date().toISOString().slice(0, 10);
  return sensorState.rows.filter((row) => String(row.timestamp_utc).slice(0, 10) === today);
}
function sensorExposureSummary() {
  const rows = todaySensorRows();
  if (!rows.length) {
    return { minutes: 0, vitaminD: 0, intervals: 0 };
  }

  let minutes = 0;
  for (let index = 1; index < rows.length; index += 1) {
    const prev = rows[index - 1];
    const current = rows[index];
    const elapsed = Math.max(0, Math.min((new Date(current.timestamp_utc) - new Date(prev.timestamp_utc)) / 60000, 30));
    if (Number(prev.uv_index || 0) > 0.2) {
      minutes += elapsed;
    }
  }

  return {
    minutes,
    vitaminD: computeWearableDose(rows),
    intervals: Math.max(0, rows.length - 1),
  };
}
function updateSensorRegionsVisibility() {
  const visible = Boolean(profile.sensorEnabled);
  $("sb-sensor-region").hidden = !visible;
  $("vd-sensor-region").hidden = !visible;
}
function currentTimezone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/London";
}
function formatClock(timestamp) {
  if (!timestamp) return "--";
  const date = typeof timestamp === "string" ? new Date(timestamp) : timestamp;
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
function locationQuery() {
  if (!profile.locationEnabled) {
    return "";
  }
  const params = new URLSearchParams({
    latitude: String(profile.latitude),
    longitude: String(profile.longitude),
    timezone_name: currentTimezone(),
  });
  return `?${params.toString()}`;
}
function refreshLocationUI() {
  locationStatus.textContent = profile.locationEnabled
    ? `Using ${profile.locationLabel} (${profile.latitude.toFixed(2)}, ${profile.longitude.toFixed(2)})`
    : "Using default project location";
}
function updateResolvedLocationName() {
  const locationName = conditions?.location_name || forecast?.location_name || resolvedLocationName || profile.locationLabel || "London";
  resolvedLocationName = locationName;
  if (profile.locationEnabled) {
    profile.locationLabel = locationName;
    localStorage.setItem("sunsafe_profile", JSON.stringify(profile));
  }
}
function requestCurrentLocation() {
  if (!navigator.geolocation) {
    locationStatus.textContent = "Location services are not available in this browser.";
    return Promise.resolve(false);
  }

  locationStatus.textContent = "Requesting your location...";
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (position) => {
        profile.latitude = Number(position.coords.latitude.toFixed(5));
        profile.longitude = Number(position.coords.longitude.toFixed(5));
        profile.locationEnabled = true;
        profile.locationLabel = "My location";
        profile.timezone = currentTimezone();
        localStorage.setItem("sunsafe_profile", JSON.stringify(profile));
        refreshLocationUI();
        resolve(true);
      },
      () => {
        locationStatus.textContent = "Location permission was denied.";
        resolve(false);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 300000 },
    );
  });
}
function sensorSnapshot() {
  const uv = sensorState.lastReadingUv ?? 0;
  const skinMult = SKIN_MULT[profile.skinType] ?? 1.75;
  const burnBare = timeToBurn(uv, skinMult, 0);
  const burnSpf = timeToBurn(uv, skinMult, profile.spf);
  const safeMinutes = safeWindow(burnBare);
  const vitdBare = vitdRate(uv, profile.exposure, skinMult, 0);
  const vitdSpf = vitdRate(uv, profile.exposure, skinMult, profile.spf);
  const vitdSafe = vitdInWindow(vitdBare, safeMinutes);
  const forecastUv = forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  return {
    uv,
    risk: riskLabel(burnBare),
    burnBare,
    burnSpf,
    safeMinutes,
    vitdBare,
    vitdSpf,
    vitdSafe,
    delta: uv - forecastUv,
  };
}
function sensorAdvice(snapshot) {
  if (snapshot.uv <= 0) return "The stored wearable feed shows very low UV at the latest timestamp.";
  if (snapshot.safeMinutes < 10) return `The latest wearable CSV reading suggests only about ${snapshot.safeMinutes.toFixed(0)} min of safe exposure.`;
  if (snapshot.delta >= 1.5) return `The wearable feed is ${snapshot.delta.toFixed(1)} UV above the local forecast, so trust the on-body reading more.`;
  if (snapshot.vitdSafe >= 200) return `The latest wearable reading suggests a useful vitamin D window of about ${snapshot.safeMinutes.toFixed(0)} min.`;
  return "The CSV sensor feed shows moderate UV. Stay within the live safe window and refresh when new rows arrive.";
}
function computeWearableDose(rows) {
  if (!rows.length) return 0;
  let total = 0;
  const skinMult = SKIN_MULT[profile.skinType] ?? 1.75;
  for (let index = 1; index < rows.length; index += 1) {
    const prev = rows[index - 1];
    const current = rows[index];
    const prevTime = new Date(prev.timestamp_utc).getTime();
    const currentTime = new Date(current.timestamp_utc).getTime();
    const elapsedHours = Math.max(0, Math.min((currentTime - prevTime) / 3600000, 2));
    total += vitdRate(prev.uv_index, profile.exposure, skinMult, 0) * elapsedHours;
  }
  return total;
}
function applyWearableFeed(feed) {
  const rows = [...(feed?.rows || [])].sort((a, b) => (a.timestamp_utc > b.timestamp_utc ? 1 : -1));
  const latest = rows[rows.length - 1] || null;
  sensorState.sensorId = feed?.sensor_id || "";
  sensorState.sourceFile = feed?.source_file || "";
  sensorState.rows = rows;
  sensorState.rowCount = feed?.row_count || rows.length;
  sensorState.lastReadingUv = latest ? Number(latest.uv_index) : null;
  sensorState.lastReadingAt = latest ? new Date(latest.timestamp_utc) : null;
  sensorState.cumulativeVitd = computeWearableDose(rows);
}

async function fetchWearableFeed() {
  try {
    const feed = await api("/wearable-sensor-feed?limit=48");
    applyWearableFeed(feed);
    return true;
  } catch {
    sensorState = {
      sensorId: "",
      sourceFile: "",
      lastReadingUv: null,
      lastReadingAt: null,
      cumulativeVitd: 0,
      rows: [],
      rowCount: 0,
    };
    return false;
  }
}
function plannerSlots() {
  return hourlyTimeline
    .filter((point) => {
      const hour = Number(String(point.timestamp).slice(11, 13));
      return hour >= 7 && hour <= 19;
    })
    .map((point) => {
      const burnBare = timeToBurn(point.uv_index, SKIN_MULT[profile.skinType] ?? 1.75, 0);
      const safeMinutes = safeWindow(burnBare);
      const risk = riskLabel(burnBare);
      let level = "low";
      if (safeMinutes < 15) level = "high";
      else if (safeMinutes < 30) level = "moderate";

      return {
        label: point.local_hour_label,
        uv: point.uv_index,
        risk,
        safeMinutes,
        level,
        cloudCover: point.cloud_cover,
      };
    });
}

/* ═════ Theme engine ═════ */
function pickTheme() {
  if (profile.nightMode) return "night";
  const uv    = conditions?.uv_index ?? forecast?.pred_uv_mean ?? 3;
  const cloud = conditions?.cloud_cover ?? forecast?.pred_cloud_mean ?? 40;
  if (cloud > 80 && uv < 1.5) return "grey";
  if (uv >= 8) return "fire";
  return "beach";
}
function applyTheme() {
  document.body.setAttribute("data-theme", pickTheme());
}

/* ═════ Side panel ═════ */
function openPanel()  { sidePanel.classList.add("open"); overlay.classList.add("open"); }
function closePanel() { sidePanel.classList.remove("open"); overlay.classList.remove("open"); }
btnMenu.addEventListener("click", openPanel);
spClose.addEventListener("click", closePanel);
overlay.addEventListener("click", closePanel);

/* ═════ Tabs ═════ */
document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(t => { t.classList.remove("active"); t.setAttribute("aria-selected","false"); });
    document.querySelectorAll(".pane").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    btn.setAttribute("aria-selected","true");
    const pane = $("pane-" + btn.dataset.tab);
    if (pane) pane.classList.add("active");
  });
});

/* ═════ Profile persistence (localStorage) ═════ */
function loadProfile() {
  try {
    const saved = JSON.parse(localStorage.getItem("sunsafe_profile"));
    if (saved) Object.assign(profile, saved);
  } catch { /* ignore */ }
  inpSkin.value     = profile.skinType;
  inpExposure.value = profile.exposure;
  inpSpf.value      = profile.spf;
  inpNight.checked  = profile.nightMode;
  inpSensorEnabled.checked = Boolean(profile.sensorEnabled);
  profile.timezone = profile.timezone || currentTimezone();
  profile.locationLabel = profile.locationLabel || "London";
  refreshLocationUI();
  updateSensorRegionsVisibility();
}
async function syncProfileToBackend() {
  const payload = {
    user_id: profile.userId,
    timezone: profile.timezone || currentTimezone(),
    skin_type: profile.skinType,
    exposure_fraction: profile.exposure,
    latitude: profile.latitude,
    longitude: profile.longitude,
    push_subscription_json: "",
    high_risk_threshold_minutes: 30,
  };
  return apiJson(`/profiles/${profile.userId}`, "PUT", payload);
}

async function fetchExposureEvents() {
  try {
    exposureEvents = await api(`/profiles/${profile.userId}/exposure-events?limit=50`);
  } catch {
    exposureEvents = [];
  }
}

async function fetchHourlyTimeline() {
  try {
    const timeline = await api(`/hourly-timeline${locationQuery()}`);
    hourlyTimeline = timeline.points || [];
    if (timeline.location_name) {
      resolvedLocationName = timeline.location_name;
    }
  } catch {
    hourlyTimeline = [];
  }
}

async function saveProfile() {
  profile.skinType  = parseInt(inpSkin.value, 10);
  profile.exposure  = parseFloat(inpExposure.value);
  profile.spf       = clamp(parseInt(inpSpf.value, 10) || 0, 0, 100);
  profile.sensorEnabled = inpSensorEnabled.checked;
  profile.nightMode = inpNight.checked;
  profile.timezone = currentTimezone();
  localStorage.setItem("sunsafe_profile", JSON.stringify(profile));
  try {
    await syncProfileToBackend();
    profileStatus.textContent = "Saved ✓";
  } catch {
    profileStatus.textContent = "Saved locally";
  }
  setTimeout(() => { profileStatus.textContent = ""; }, 2000);
  applyTheme();
  await fetchExposureEvents();
  renderAll();
}
btnSave.addEventListener("click", () => { void saveProfile(); });
btnUseLocation.addEventListener("click", async () => {
  const granted = await requestCurrentLocation();
  if (!granted) {
    return;
  }
  try {
    await syncProfileToBackend();
    await fetchAll();
    renderAll();
    locationStatus.textContent = `Using ${profile.locationLabel} (${profile.latitude.toFixed(2)}, ${profile.longitude.toFixed(2)})`;
  } catch {
    locationStatus.textContent = "Location saved, but live refresh failed.";
  }
});
btnSensorRefresh.addEventListener("click", async () => {
  $('wr-status').textContent = 'Refreshing CSV feed...';
  const ok = await fetchWearableFeed();
  renderWearableTab();
  renderWRChart();
  $('wr-status').textContent = ok
    ? `Loaded ${sensorState.rowCount} rows from ${sensorState.sourceFile}`
    : "Could not load wearable sensor CSV feed.";
});
btnSensorSample.addEventListener("click", async () => {
  const ok = await fetchWearableFeed();
  renderWearableTab();
  renderWRChart();
  $("wr-status").textContent = ok
    ? `Sample CSV loaded from ${sensorState.sourceFile}`
    : "Sample CSV is not available.";
});
inpNight.addEventListener("change", () => {
  profile.nightMode = inpNight.checked;
  localStorage.setItem("sunsafe_profile", JSON.stringify(profile));
  applyTheme();
});
inpSensorEnabled.addEventListener("change", () => {
  profile.sensorEnabled = inpSensorEnabled.checked;
  localStorage.setItem("sunsafe_profile", JSON.stringify(profile));
  updateSensorRegionsVisibility();
  renderAll();
});
$("btn-ble-connect").addEventListener("click", () => { void connectBLE(); });
$("btn-ble-simulate").addEventListener("click", () => { void simulateBLEFromCSV(); });
btnLogExposure.addEventListener("click", async () => {
  const minutes = clamp(parseInt(logMinutes.value, 10) || 0, 0, 240);
  const spf = clamp(parseInt(logSpf.value, 10) || 0, 0, 100);
  const notes = (logNotes.value || "").trim();

  if (minutes <= 0) {
    logStatus.textContent = "Enter minutes first.";
    return;
  }

  logStatus.textContent = "Saving...";
  try {
    await syncProfileToBackend();
    await apiJson(`/profiles/${profile.userId}/exposure-events`, "POST", {
      event_time_utc: new Date().toISOString(),
      minutes_outdoors: minutes,
      sunscreen_spf: spf,
      notes,
    });
    await fetchExposureEvents();
    renderAll();
    logStatus.textContent = "Exposure logged ✓";
    logMinutes.value = "15";
    logSpf.value = String(profile.spf || 0);
    logNotes.value = "";
  } catch {
    logStatus.textContent = "Could not save exposure.";
  }
  setTimeout(() => { logStatus.textContent = ""; }, 2500);
});

/* ═════ Data fetching ═════ */
async function fetchAll() {
  await syncProfileToBackend().catch(() => null);
  const [cond, fc, hist, timeline] = await Promise.allSettled([
    api(`/latest-conditions${locationQuery()}`),
    api(`/forecast${locationQuery()}`),
    api(`/historical-daily${locationQuery() ? `${locationQuery()}&limit=14` : "?limit=14"}`),
    api(`/hourly-timeline${locationQuery()}`),
  ]);
  if (cond.status === "fulfilled") conditions = cond.value;
  if (fc.status === "fulfilled")   forecast   = fc.value;
  if (hist.status === "fulfilled") history    = hist.value;
  if (timeline.status === "fulfilled") {
    hourlyTimeline = timeline.value.points || [];
    if (timeline.value.location_name) {
      resolvedLocationName = timeline.value.location_name;
    }
  }
  updateResolvedLocationName();
  await fetchExposureEvents();
  await fetchWearableFeed();
}

/* ═════ Renderers ═════ */
function renderHomeTab() {
  const snapshot = buildSnapshot();
  const combined = buildTimeline();
  const preview = combined.slice(-3);
  const usedMinutes = todayExposureMinutes();
  const remainingMinutes = isFinite(snapshot.safeMinutes) ? Math.max(0, snapshot.safeMinutes - usedMinutes) : Infinity;
  const slots = plannerSlots();

  $("home-eyebrow").textContent = forecast ? `Forecast for ${forecast.target_date}` : "Today at a glance";
  $("home-headline").textContent = snapshot.headline;
  $("home-summary").textContent = snapshot.callout;
  $("home-profile-chip").textContent = `Type ${profile.skinType} • ${profileExposureLabel(profile.exposure)}`;
  $("home-weather-chip").textContent = `${weatherIcon(snapshot.uv, snapshot.cloud)} UV ${snapshot.uv.toFixed(1)} • ${snapshot.temp.toFixed(0)} C`;

  const homeRisk = $("home-risk");
  homeRisk.textContent = snapshot.risk;
  homeRisk.setAttribute("data-risk", snapshot.risk);

  $("home-burn").textContent = isFinite(snapshot.burnBare)
    ? `${snapshot.burnBare.toFixed(0)} min bare skin${profile.spf > 0 ? ` • ${snapshot.burnSpf.toFixed(0)} min with SPF ${profile.spf}` : ""}`
    : "No immediate burn risk";

  $("home-vitd").textContent = isFinite(snapshot.safeMinutes)
    ? `${snapshot.vitdSafe.toFixed(0)} IU`
    : `${snapshot.vitdBare.toFixed(0)} IU/hr`;
  $("home-vitd-detail").textContent = isFinite(snapshot.safeMinutes)
    ? `${snapshot.safeMinutes.toFixed(0)} min safe window • ${snapshot.vitdBare.toFixed(0)} IU/hr bare skin`
    : "Vitamin D production is limited with current UV";

  $("home-window").textContent = bestWindowText(hourlyTimeline);
  $("home-window-detail").textContent = isFinite(snapshot.safeMinutes)
    ? `Safe for about ${snapshot.safeMinutes.toFixed(0)} min before sunscreen or shade`
    : "No time pressure from UV right now";

  $("home-confidence").textContent = snapshot.confidence;
  $("home-confidence-detail").textContent = forecast
    ? forecast.source === "open-meteo-daily-forecast"
      ? `Live forecast for ${resolvedLocationName}`
      : `Model uncertainty ±${forecast.pred_uv_std.toFixed(2)} UV`
    : "Using live conditions instead of a forecast";

  $("home-protection").textContent = snapshot.protection;
  $("home-peak").textContent = peakWindowText(hourlyTimeline);
  $("home-callout").textContent = snapshot.uv <= 0
    ? "Try diet or supplements if vitamin D is a concern."
    : snapshot.vitdSafe >= 200
      ? `A short session can yield about ${snapshot.vitdSafe.toFixed(0)} IU.`
      : `Short exposure only gives about ${snapshot.vitdSafe.toFixed(0)} IU today.`;

  $("planner-caption").textContent = snapshot.uv <= 0
    ? "Low UV all day — useful for comfort, not for vitamin D production."
    : "Real hourly UV forecast for today: green is more comfortable, orange/red means shorter safe windows.";
  $("planner-chip").textContent = hourlyTimeline.length ? `${hourlyTimeline.length} hourly points` : "Forecast unavailable";

  const planner = $("planner-strip");
  planner.innerHTML = "";
  slots.forEach((slot) => {
    const el = document.createElement("div");
    el.className = "planner-slot";
    el.setAttribute("data-level", slot.level);
    el.innerHTML = `
      <div class="planner-time">${slot.label}</div>
      <div class="planner-risk">UV ${slot.uv.toFixed(1)} • ${slot.risk}</div>
      <div class="planner-meta">${slot.safeMinutes === Infinity ? "Easy" : `${Math.max(0, slot.safeMinutes).toFixed(0)}m safe`}</div>
    `;
    planner.appendChild(el);
  });

  $("exposure-used").textContent = `${usedMinutes.toFixed(0)} min`;
  $("exposure-remaining").textContent = remainingMinutes === Infinity
    ? "You still have plenty of margin today."
    : remainingMinutes > 0
      ? `About ${remainingMinutes.toFixed(0)} min left before your modelled safe window is used.`
      : "You have used your safe window for today — choose shade or sunscreen now.";

  const container = $("home-days");
  container.innerHTML = "";
  preview.forEach((day) => {
    container.appendChild(makeDayCard(day, "home"));
  });
}

function renderForecastTab() {
  const uv    = forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  const cloud = forecast?.pred_cloud_mean ?? conditions?.cloud_cover ?? 0;
  const temp  = conditions?.temperature_2m ?? 0;
  const humid = conditions?.relative_humidity_2m ?? 0;

  $("fc-uv").textContent    = uv.toFixed(1);
  $("fc-temp").textContent  = `${temp.toFixed(1)} °C  ·  ${humid.toFixed(0)} % humidity`;
  $("fc-cloud").textContent = `Cloud cover ${cloud.toFixed(0)} %`;
  $("fc-status").textContent = forecast
    ? forecast.source === "open-meteo-daily-forecast"
      ? `Forecast for ${resolvedLocationName} on ${forecast.target_date}`
      : `Forecast for ${forecast.target_date} (±${forecast.pred_uv_std.toFixed(2)})`
    : "Live conditions";

  /* day cards */
  const container = $("fc-days");
  container.innerHTML = "";

  const combined = buildTimeline();
  combined.forEach(d => {
    container.appendChild(makeDayCard(d, "forecast"));
  });
}

function renderSunburnTab() {
  const sm   = SKIN_MULT[profile.skinType] ?? 1.75;
  const spf  = profile.spf;
  const uv   = forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  const burnBare = timeToBurn(uv, sm, 0);
  const burnSpf  = timeToBurn(uv, sm, spf);
  const risk = riskLabel(burnBare);
  const sw   = safeWindow(burnBare);
  const sensorSummary = sensorExposureSummary();
  const wearableSnapshot = sensorSnapshot();

  const el = $('sb-risk');
  el.textContent = risk;
  el.setAttribute('data-risk', risk);

  if (!isFinite(burnBare)) {
    $('sb-burn').textContent = 'No burn risk at this UV level';
  } else if (spf > 0) {
    $('sb-burn').textContent = `≈ ${burnBare.toFixed(0)} min bare skin · ${burnSpf.toFixed(0)} min with SPF ${spf}`;
  } else {
    $('sb-burn').textContent = `≈ ${burnBare.toFixed(0)} min until burn (no sunscreen)`;
  }

  // Smart advice using safe window
  if (isFinite(sw)) {
    const vdBare = vitdRate(uv, profile.exposure, sm, 0);
    const vdGain = vitdInWindow(vdBare, sw);
    if (sw >= 60) {
      $('sb-advice').textContent = `Safe window: ~${sw.toFixed(0)} min — you’ll gain ~${vdGain.toFixed(0)} IU vitamin D. ${uv >= 8 ? 'UV is extreme — seek shade 11 AM–3 PM.' : ''}`;
    } else if (sw >= 10) {
      $('sb-advice').textContent = `Safe window: ~${sw.toFixed(0)} min for ~${vdGain.toFixed(0)} IU vitamin D. Apply sunscreen after.`;
    } else {
      $('sb-advice').textContent = `Very short safe window (~${sw.toFixed(0)} min). Apply sunscreen immediately.`;
    }
  } else {
    $('sb-advice').textContent = adviceText(risk);
  }

  $("sb-sensor-region").hidden = !profile.sensorEnabled;
  if (profile.sensorEnabled) {
    const safeShare = isFinite(wearableSnapshot.safeMinutes) && wearableSnapshot.safeMinutes > 0
      ? (sensorSummary.minutes / wearableSnapshot.safeMinutes) * 100
      : null;

    $('sb-sensor-minutes').textContent = `${sensorSummary.minutes.toFixed(0)} min`;
    $('sb-sensor-detail').textContent = sensorState.lastReadingAt
      ? `Estimated from ${sensorSummary.intervals} sensor intervals captured today.`
      : 'No sensor readings available yet for today.';

    $('sb-sensor-window').textContent = safeShare == null
      ? 'Low risk'
      : `${Math.round(safeShare)}%`;
    $('sb-sensor-window-detail').textContent = sensorState.lastReadingAt
      ? safeShare == null
        ? 'Current sensor UV suggests no immediate burn pressure.'
        : sensorSummary.minutes <= wearableSnapshot.safeMinutes
          ? `About ${(wearableSnapshot.safeMinutes - sensorSummary.minutes).toFixed(0)} min remain against the latest sensor safe window.`
          : `About ${(sensorSummary.minutes - wearableSnapshot.safeMinutes).toFixed(0)} min beyond the latest sensor safe window.`
      : 'Enable and load the sensor feed to compare tracked time with safe exposure.';
  }

  const container = $('sb-days');
  container.innerHTML = '';
  history.forEach(d => { container.appendChild(makeDayCard(d, 'sunburn')); });
}

function renderVitDTab() {
  const sm   = SKIN_MULT[profile.skinType] ?? 1.75;
  const exp  = profile.exposure;
  const spf  = profile.spf;
  const uv   = forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  const sensorSummary = sensorExposureSummary();

  const rateBare = vitdRate(uv, exp, sm, 0);
  const rateSpf  = vitdRate(uv, exp, sm, spf);
  const burnBare = timeToBurn(uv, sm, 0);
  const sw       = safeWindow(burnBare);
  const vdGain   = vitdInWindow(rateBare, sw);

  $('vd-rate').textContent  = `${rateBare.toFixed(0)} IU/hr`;

  if (spf > 0) {
    $('vd-daily').textContent = `${rateSpf.toFixed(0)} IU/hr with SPF ${spf} · ~${vdGain.toFixed(0)} IU in safe window`;
  } else {
    $('vd-daily').textContent = isFinite(sw)
      ? `~${vdGain.toFixed(0)} IU in your ${sw.toFixed(0)}-min safe window (no sunscreen)`
      : `${rateBare.toFixed(0)} IU per hour of exposure`;
  }

  // Smart recommendation
  if (uv >= 3 && uv < 6 && spf === 0 && isFinite(sw) && sw >= 15) {
    $('vd-advice').textContent = `Ideal UV for vitamin D! Go out for ${Math.min(sw, 30).toFixed(0)} min unprotected, then apply sunscreen.`;
  } else if (vdGain >= 600) {
    $('vd-advice').textContent = 'Great vitamin D potential today — safe window covers your daily needs.';
  } else if (vdGain >= 200) {
    $('vd-advice').textContent = 'Moderate vitamin D yield — spend time outdoors within your safe window.';
  } else if (uv > 0) {
    $('vd-advice').textContent = 'Low vitamin D yield — consider supplements or longer safe-window exposure.';
  } else {
    $('vd-advice').textContent = 'No UV — vitamin D production unavailable. Consider dietary sources.';
  }

  $("vd-sensor-region").hidden = !profile.sensorEnabled;
  if (profile.sensorEnabled) {
    $('vd-sensor-dose').textContent = `${sensorSummary.vitaminD.toFixed(0)} IU`;
    $('vd-sensor-dose-detail').textContent = sensorState.lastReadingAt
      ? `Estimated vitamin D gain from ${sensorSummary.minutes.toFixed(0)} min of tracked sensor exposure today.`
      : 'No sensor-derived vitamin D is available until readings are loaded.';

    $('vd-sensor-minutes').textContent = `${sensorSummary.minutes.toFixed(0)} min`;
    $('vd-sensor-minutes-detail').textContent = sensorState.lastReadingAt
      ? `Latest sensor row at ${formatClock(sensorState.lastReadingAt)} with UV ${Number(sensorState.lastReadingUv || 0).toFixed(1)}.`
      : 'Load the sensor feed to start exposure logging in this tab.';
  }

  const container = $('vd-days');
  container.innerHTML = '';
  history.forEach(d => { container.appendChild(makeDayCard(d, 'vitamind')); });
}

function renderWearableTab() {
  const snapshot = sensorSnapshot();
  const uvText = sensorState.lastReadingUv != null ? `UV ${snapshot.uv.toFixed(1)}` : "--";
  $("wr-uv").textContent = uvText;
  $("wr-last-seen").textContent = sensorState.lastReadingAt
    ? `Last CSV row at ${formatClock(sensorState.lastReadingAt)} from ${sensorState.sensorId || "sensor"}`
    : "Waiting for stored readings";

  const riskEl = $("wr-risk");
  riskEl.textContent = sensorState.lastReadingUv != null ? snapshot.risk : "--";
  if (sensorState.lastReadingUv != null) {
    riskEl.setAttribute("data-risk", snapshot.risk);
  }

  $("wr-burn").textContent = sensorState.lastReadingUv != null
    ? `≈ ${snapshot.burnBare.toFixed(0)} min bare skin${profile.spf > 0 ? ` • ${snapshot.burnSpf.toFixed(0)} min with SPF ${profile.spf}` : ""}`
    : "Load the wearable CSV feed to calculate on-body burn time.";

  $("wr-vitd").textContent = sensorState.lastReadingUv != null
    ? `${snapshot.vitdBare.toFixed(0)} IU/hr`
    : "--";
  $("wr-vitd-detail").textContent = sensorState.lastReadingUv != null
    ? `${snapshot.vitdSafe.toFixed(0)} IU in a ${snapshot.safeMinutes.toFixed(0)} min safe window`
    : "Vitamin D guidance will appear after the CSV feed is loaded.";

  $("wr-dose").textContent = `${sensorState.cumulativeVitd.toFixed(0)} IU`;
  $("wr-dose-detail").textContent = sensorState.lastReadingAt
    ? `Estimated from ${sensorState.rowCount} CSV rows in ${sensorState.sourceFile || "sensor feed"}`
    : "No cumulative wearable exposure tracked yet.";

  const deltaLabel = sensorState.lastReadingUv != null
    ? `${snapshot.delta >= 0 ? "+" : ""}${snapshot.delta.toFixed(1)} UV`
    : "--";
  $("wr-delta").textContent = deltaLabel;
  $("wr-delta-detail").textContent = sensorState.lastReadingUv != null
    ? `Compared with ${resolvedLocationName} forecast / live weather`
    : "Forecast comparison appears once the wearable starts reading.";

  $("wr-advice").textContent = sensorState.lastReadingUv != null
    ? sensorAdvice(snapshot)
    : "Load a wearable CSV feed to receive on-body guidance.";

  const readings = $("wr-readings");
  readings.innerHTML = "";
  [...sensorState.rows].reverse().forEach((reading) => {
    const card = document.createElement("div");
    card.className = "sensor-reading-card";
    const skinMult = SKIN_MULT[profile.skinType] ?? 1.75;
    const burn = timeToBurn(Number(reading.uv_index), skinMult, 0);
    const temp = reading.device_temperature_c != null ? `${Number(reading.device_temperature_c).toFixed(1)}°C` : "";
    const rh = reading.relative_humidity_pct != null ? `${Number(reading.relative_humidity_pct).toFixed(0)}%RH` : "";
    const envLine = [temp, rh].filter(Boolean).join(" · ");
    card.innerHTML = `
      <div class="sensor-reading-time">${formatClock(reading.timestamp_utc)} • ${reading.sensor_status || "ok"}</div>
      <div class="sensor-reading-value">UV ${Number(reading.uv_index).toFixed(1)}</div>
      <div class="sensor-reading-meta">${envLine ? envLine + " · " : ""}${isFinite(burn) ? `${burn.toFixed(0)} min to burn` : "No immediate burn risk"}</div>
    `;
    readings.appendChild(card);
  });
}

function adviceText(risk) {
  switch (risk) {
    case "Extreme":  return "Seek shade immediately — use SPF 50+, hat, long sleeves.";
    case "Very High": return "Limit midday sun — apply SPF 30+ every 2 hours.";
    case "High":     return "Wear sunscreen and a hat outdoors.";
    case "Moderate": return "Some protection advised for extended time outside.";
    default:         return "Enjoy the outdoors! Minimal risk today.";
  }
}

/* ── Timeline builder ── */
function buildTimeline() {
  const rows = [...history];
  if (forecast) {
    const alreadyHas = rows.some(r => r.date === forecast.target_date);
    if (!alreadyHas) {
      rows.push({
        date: forecast.target_date,
        uv_index_max: forecast.pred_uv_mean,
        temperature_2m_max: null,
        temperature_2m_min: null,
        cloud_cover_mean: forecast.pred_cloud_mean,
        isForecast: true,
      });
    }
  }
  rows.sort((a, b) => (a.date > b.date ? 1 : -1));
  return rows;
}

/* ── Card factory ── */
function makeDayCard(d, mode) {
  const card = document.createElement("div");
  card.className = "day-card" + (isToday(d.date) ? " today" : "");

  const uv    = d.uv_index_max ?? 0;
  const cloud = d.cloud_cover_mean ?? 0;
  const sm    = SKIN_MULT[profile.skinType] ?? 1.75;
  const exp   = profile.exposure;
  const burnBare = timeToBurn(uv, sm, 0);
  const sw = safeWindow(burnBare);
  const risk = riskLabel(burnBare);

  let middle = "";
  if (mode === "home") {
    const rateBare = vitdRate(uv, exp, sm, 0);
    const vdGain = vitdInWindow(rateBare, sw);
    middle = `<span class="dc-uv">UV ${uv.toFixed(1)}</span>
              <span class="dc-risk" style="color:${riskColour(risk)}">${risk}</span>
              <span class="dc-uv">${isFinite(sw) ? `${sw.toFixed(0)}m safe` : "Low pressure"}</span>
              <span class="dc-uv">${vdGain.toFixed(0)} IU</span>`;
  } else if (mode === "forecast") {
    const tMax = d.temperature_2m_max != null ? `${Number(d.temperature_2m_max).toFixed(0)}°` : "—";
    const tMin = d.temperature_2m_min != null ? `${Number(d.temperature_2m_min).toFixed(0)}°` : "";
    middle = `<span class="dc-temp">${tMax}${tMin ? " / " + tMin : ""}</span>
              <span class="dc-uv">UV ${uv.toFixed(1)}</span>`;
  } else if (mode === "sunburn") {
    const swTxt = isFinite(sw) ? `${sw.toFixed(0)}m safe` : "";
    middle = `<span class="dc-uv">UV ${uv.toFixed(1)}</span>
              <span class="dc-risk" style="color:${riskColour(risk)}">${risk}</span>
              ${swTxt ? `<span class="dc-uv">${swTxt}</span>` : ""}`;
  } else {
    const rateBare = vitdRate(uv, exp, sm, 0);
    const vdGain = vitdInWindow(rateBare, sw);
    middle = `<span class="dc-uv">UV ${uv.toFixed(1)}</span>
              <span class="dc-risk">${rateBare.toFixed(0)} IU/hr</span>
              ${isFinite(sw) ? `<span class="dc-uv">${vdGain.toFixed(0)} IU safe</span>` : ""}`;
  }

  card.innerHTML = `
    <span class="dc-day">${shortDay(d.date)}</span>
    <span class="dc-icon">${weatherIcon(uv, cloud)}</span>
    ${middle}
    ${d.isForecast ? '<span class="dc-uv" style="font-style:italic">forecast</span>' : ""}
  `;
  return card;
}

function riskColour(risk) {
  switch (risk) {
    case "Extreme": return "#c0392b";
    case "Very High": return "#e74c3c";
    case "High": return "#e67e22";
    case "Moderate": return "#f1c40f";
    default: return "#27ae60";
  }
}

/* ═════ Master render ═════ */
function renderAll() {
  applyTheme();
  updateResolvedLocationName();
  updateSensorRegionsVisibility();
  renderHomeTab();
  renderForecastTab();
  renderSunburnTab();
  renderVitDTab();
  renderWearableTab();
  updateProgressBars();
  updateBLEBanners();
  renderSBChart();
  renderVDChart();
  renderFCChart();
  renderWRChart();
  renderHomeSparkline();
  $("topbar-location").textContent = resolvedLocationName;
  refreshLocationUI();
}

/* ═════ Init ═════ */
async function init() {
  loadProfile();
  logSpf.value = String(profile.spf || 0);
  applyTheme();
  addNotifToast();
  restoreCumulativeState();
  await fetchAll();
  renderAll();
}
init();

/* ═══════════════════════════════════════════════════
   NOTIFICATION TOAST
   ═══════════════════════════════════════════════════ */
function addNotifToast() {
  if ($("notif-toast")) return;
  const el = document.createElement("div");
  el.className = "notif-toast";
  el.id = "notif-toast";
  document.body.appendChild(el);
}
function showToast(message, type) {
  const t = $("notif-toast");
  if (!t) return;
  t.textContent = message;
  t.className = "notif-toast " + (type || "info");
  requestAnimationFrame(() => t.classList.add("show"));
  setTimeout(() => t.classList.remove("show"), 4500);
}

/* ═══════════════════════════════════════════════════
   PUSH NOTIFICATIONS (browser Notification API + Capacitor)
   ═══════════════════════════════════════════════════ */
function requestNotifPermission() {
  if ("Notification" in window && Notification.permission === "default") {
    Notification.requestPermission();
  }
}
function sendLocalNotification(title, body) {
  // Try Capacitor local notifications first (when in APK)
  if (window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.LocalNotifications) {
    window.Capacitor.Plugins.LocalNotifications.schedule({
      notifications: [{
        title,
        body,
        id: Date.now(),
        schedule: { at: new Date() },
      }],
    });
    return;
  }
  // Fallback: browser Notification API
  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body, icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>☀️</text></svg>" });
  }
  // Always show in-app toast as well
  showToast(`${title}: ${body}`, title.includes("Warning") ? "warn" : "info");
}

/* ═══════════════════════════════════════════════════
   WEB BLUETOOTH — LIVE SENSOR
   ═══════════════════════════════════════════════════ */
async function connectBLE() {
  if (!navigator.bluetooth) {
    showToast("Bluetooth not available in this browser", "warn");
    return;
  }
  try {
    // Request a BLE device advertising a custom UV service or generic environmental sensing (0x181A)
    bleDevice = await navigator.bluetooth.requestDevice({
      filters: [{ services: [0x181A] }],
      optionalServices: [0x181A],
    });
    bleDevice.addEventListener("gattserverdisconnected", onBLEDisconnect);
    const server = await bleDevice.gatt.connect();
    const service = await server.getPrimaryService(0x181A);
    // Try UV Index characteristic (0x2A76) or a generic read
    try {
      const uvChar = await service.getCharacteristic(0x2A76);
      await uvChar.startNotifications();
      uvChar.addEventListener("characteristicvaluechanged", onBLEUvNotify);
    } catch {
      // Fallback: poll manually
      startBLEPoll(service);
    }
    bleConnected = true;
    showToast("BLE sensor connected", "info");
    requestNotifPermission();
    updateBLEBanners();
  } catch (err) {
    if (err.name !== "NotFoundError") {
      showToast("BLE connection failed: " + err.message, "warn");
    }
  }
}
function onBLEDisconnect() {
  bleConnected = false;
  bleLiveUv = null;
  if (blePollTimer) { clearInterval(blePollTimer); blePollTimer = null; }
  updateBLEBanners();
  showToast("BLE sensor disconnected", "warn");
}
function onBLEUvNotify(event) {
  const value = event.target.value;
  bleLiveUv = value.getUint8(0) / 10; // UV index * 10 encoding
  processBLEReading(bleLiveUv);
}
function startBLEPoll(service) {
  blePollTimer = setInterval(async () => {
    try {
      const char = await service.getCharacteristic(0x2A76);
      const value = await char.readValue();
      bleLiveUv = value.getUint8(0) / 10;
      processBLEReading(bleLiveUv);
    } catch { /* ignore read error */ }
  }, 10000);
}
function processBLEReading(uv) {
  const now = new Date();
  // Track cumulative exposure & vitamin D
  if (lastBleTimestamp) {
    const elapsedMin = (now - lastBleTimestamp) / 60000;
    if (elapsedMin > 0 && elapsedMin < 30 && uv > 0.2) {
      cumulativeBurnMinutes += elapsedMin;
      const sm = SKIN_MULT[profile.skinType] ?? 1.75;
      const rate = vitdRate(uv, profile.exposure, sm, 0);
      cumulativeVitdIU += rate * (elapsedMin / 60);
    }
  }
  lastBleTimestamp = now;

  bleHistory.push({ time: now, uv });
  if (bleHistory.length > 360) bleHistory.shift(); // keep last ~1 hour at 10s intervals

  // Check burn limit
  const sm = SKIN_MULT[profile.skinType] ?? 1.75;
  const burnLimit = timeToBurn(uv, sm, profile.spf);
  if (isFinite(burnLimit) && cumulativeBurnMinutes >= burnLimit * 0.75) {
    sendLocalNotification(
      "⚠️ Sun Safety Warning",
      `You've been exposed for ${cumulativeBurnMinutes.toFixed(0)} min — approaching your safe limit of ${burnLimit.toFixed(0)} min!`
    );
  }

  // Check vitamin D milestone
  if (cumulativeVitdIU >= DAILY_VITD_TARGET && cumulativeVitdIU - (vitdRate(uv, profile.exposure, sm, 0) * 0.17) < DAILY_VITD_TARGET) {
    sendLocalNotification(
      "🎉 Vitamin D Goal Reached",
      `You've produced ~${cumulativeVitdIU.toFixed(0)} IU today — daily target met!`
    );
  }

  saveCumulativeState();
  updateProgressBars();
  updateBLEBanners();
  renderSBChart();
  renderVDChart();
}

/* ═══════════════════════════════════════════════════
   SIMULATED BLE (uses wearable CSV data for demo)
   ═══════════════════════════════════════════════════ */
function simulateBLEFromCSV() {
  if (!sensorState.rows.length) {
    showToast("Load the wearable CSV feed first", "warn");
    return;
  }
  bleConnected = true;
  bleHistory = [];
  let idx = 0;
  const rows = todaySensorRows().length ? todaySensorRows() : sensorState.rows.slice(-100);
  showToast("Simulating BLE from sensor CSV data", "info");
  updateBLEBanners();

  if (blePollTimer) clearInterval(blePollTimer);
  blePollTimer = setInterval(() => {
    if (idx >= rows.length) {
      clearInterval(blePollTimer);
      blePollTimer = null;
      return;
    }
    const row = rows[idx];
    bleLiveUv = Number(row.uv_index || 0);
    processBLEReading(bleLiveUv);
    idx++;
  }, 1000); // 1 reading per second for demo speed
}

/* ═══════════════════════════════════════════════════
   CUMULATIVE STATE PERSISTENCE (per day)
   ═══════════════════════════════════════════════════ */
function saveCumulativeState() {
  const today = new Date().toISOString().slice(0, 10);
  localStorage.setItem("sunsafe_cumulative", JSON.stringify({
    date: today,
    burnMinutes: cumulativeBurnMinutes,
    vitdIU: cumulativeVitdIU,
  }));
}
function restoreCumulativeState() {
  try {
    const saved = JSON.parse(localStorage.getItem("sunsafe_cumulative"));
    const today = new Date().toISOString().slice(0, 10);
    if (saved && saved.date === today) {
      cumulativeBurnMinutes = saved.burnMinutes || 0;
      cumulativeVitdIU = saved.vitdIU || 0;
    }
  } catch { /* ignore */ }
}

/* ═══════════════════════════════════════════════════
   PROGRESS BARS
   ═══════════════════════════════════════════════════ */
function updateProgressBars() {
  const sm = SKIN_MULT[profile.skinType] ?? 1.75;
  const uv = bleLiveUv ?? forecast?.pred_uv_mean ?? conditions?.uv_index ?? 0;
  const burnLimit = timeToBurn(uv, sm, profile.spf);

  // Sun Safety progress bar — warning style
  const sbFill = $("sb-progress-fill");
  const sbLabel = $("sb-progress-label");
  const sbHint = $("sb-progress-hint");
  if (sbFill && sbLabel) {
    const totalExposure = cumulativeBurnMinutes + todayExposureMinutes();
    const pct = isFinite(burnLimit) ? clamp((totalExposure / burnLimit) * 100, 0, 100) : 0;
    sbFill.style.width = pct + "%";
    sbLabel.textContent = isFinite(burnLimit)
      ? `${totalExposure.toFixed(0)} / ${burnLimit.toFixed(0)} min`
      : "Low risk";
    if (sbHint) {
      if (pct >= 90) sbHint.textContent = "⚠️ You are at or past your safe exposure limit! Seek shade.";
      else if (pct >= 65) sbHint.textContent = "Getting close to your limit — consider sun protection.";
      else sbHint.textContent = "Tracking cumulative exposure against your burn time.";
    }
  }

  // Vitamin D progress bar — intake style
  const vdFill = $("vd-progress-fill");
  const vdLabel = $("vd-progress-label");
  const vdHint = $("vd-progress-hint");
  if (vdFill && vdLabel) {
    const totalVitd = cumulativeVitdIU + (sensorExposureSummary().vitaminD || 0);
    const pct = clamp((totalVitd / DAILY_VITD_TARGET) * 100, 0, 100);
    vdFill.style.width = pct + "%";
    vdLabel.textContent = `${totalVitd.toFixed(0)} / ${DAILY_VITD_TARGET} IU`;
    if (vdHint) {
      if (pct >= 100) vdHint.textContent = "🎉 Daily vitamin D target reached!";
      else if (pct >= 50) vdHint.textContent = "Good progress — over halfway to your daily target.";
      else vdHint.textContent = "Track your vitamin D production towards the daily recommended intake.";
    }
  }
}

/* ═══════════════════════════════════════════════════
   BLE BANNERS
   ═══════════════════════════════════════════════════ */
function updateBLEBanners() {
  const banners = [
    { banner: "sb-ble-banner", dot: "sb-ble-dot", label: "sb-ble-label", uv: "sb-ble-uv" },
    { banner: "vd-ble-banner", dot: "vd-ble-dot", label: "vd-ble-label", uv: "vd-ble-uv" },
  ];
  banners.forEach(({ banner, dot, label, uv }) => {
    const b = $(banner);
    if (!b) return;
    b.hidden = !bleConnected;
    const d = $(dot);
    if (d) { d.className = bleConnected ? "ble-dot connected" : "ble-dot"; }
    const l = $(label);
    if (l) l.textContent = bleConnected ? "Live BLE Sensor" : "Sensor disconnected";
    const u = $(uv);
    if (u) u.textContent = bleLiveUv != null ? `UV ${bleLiveUv.toFixed(1)}` : "--";
  });
}

/* ═══════════════════════════════════════════════════
   CHART.JS — HISTORICAL GRAPHS
   ═══════════════════════════════════════════════════ */
function chartThemeColors() {
  const style = getComputedStyle(document.body);
  return {
    text: style.getPropertyValue("--text").trim() || "#333",
    muted: style.getPropertyValue("--text-muted").trim() || "#888",
    accent: style.getPropertyValue("--accent").trim() || "#2ec4b6",
    grid: "rgba(128,128,128,0.15)",
  };
}

function renderSBChart() {
  const canvas = $("sb-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const colors = chartThemeColors();

  // Build data: historical daily UV + today's BLE live readings
  const labels = [];
  const uvData = [];
  const burnData = [];
  const sm = SKIN_MULT[profile.skinType] ?? 1.75;

  // Historical days
  history.forEach(d => {
    labels.push(shortDay(d.date));
    uvData.push(d.uv_index_max ?? 0);
    burnData.push(timeToBurn(d.uv_index_max ?? 0, sm, 0));
  });

  // Today's hourly data from timeline if available
  if (hourlyTimeline.length && labels[labels.length - 1] !== "Now") {
    hourlyTimeline.forEach(pt => {
      labels.push(pt.local_hour_label);
      uvData.push(pt.uv_index);
      burnData.push(timeToBurn(pt.uv_index, sm, 0));
    });
  }

  // Cap burn data for chartability
  const cappedBurn = burnData.map(v => isFinite(v) ? Math.min(v, 300) : 300);

  if (sbChart) sbChart.destroy();
  sbChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "UV Index",
          data: uvData,
          borderColor: "#e74c3c",
          backgroundColor: "rgba(231,76,60,0.1)",
          fill: true,
          tension: 0.3,
          yAxisID: "y",
          pointRadius: 2,
        },
        {
          label: "Time to Burn (min)",
          data: cappedBurn,
          borderColor: colors.accent,
          borderDash: [5, 3],
          fill: false,
          tension: 0.3,
          yAxisID: "y1",
          pointRadius: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: colors.text, font: { size: 11 } } },
      },
      scales: {
        x: { ticks: { color: colors.muted, font: { size: 10 }, maxTicksLimit: 10 }, grid: { color: colors.grid } },
        y: { position: "left", title: { display: true, text: "UV Index", color: colors.muted }, ticks: { color: colors.muted }, grid: { color: colors.grid } },
        y1: { position: "right", title: { display: true, text: "Burn min", color: colors.muted }, ticks: { color: colors.muted }, grid: { drawOnChartArea: false } },
      },
    },
  });
}

function renderVDChart() {
  const canvas = $("vd-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const colors = chartThemeColors();
  const sm = SKIN_MULT[profile.skinType] ?? 1.75;
  const exp = profile.exposure;

  const labels = [];
  const vitdData = [];

  // Historical daily vitamin D potential
  history.forEach(d => {
    const uv = d.uv_index_max ?? 0;
    const rate = vitdRate(uv, exp, sm, 0);
    const burn = timeToBurn(uv, sm, 0);
    const sw = safeWindow(burn);
    const gain = vitdInWindow(rate, sw);
    labels.push(shortDay(d.date));
    vitdData.push(gain);
  });

  // Today's hourly vitamin D rate if timeline available
  if (hourlyTimeline.length) {
    hourlyTimeline.forEach(pt => {
      const rate = vitdRate(pt.uv_index, exp, sm, 0);
      labels.push(pt.local_hour_label);
      vitdData.push(rate);
    });
  }

  if (vdChart) vdChart.destroy();
  vdChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels,
      datasets: [{
        label: "Vitamin D (IU)",
        data: vitdData,
        backgroundColor: vitdData.map(v => v >= 400 ? "rgba(39,174,96,0.6)" : v >= 100 ? "rgba(86,204,242,0.6)" : "rgba(200,200,200,0.5)"),
        borderColor: vitdData.map(v => v >= 400 ? "#27ae60" : v >= 100 ? "#56ccf2" : "#bbb"),
        borderWidth: 1,
        borderRadius: 4,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { color: colors.text, font: { size: 11 } } },
      },
      scales: {
        x: { ticks: { color: colors.muted, font: { size: 10 }, maxTicksLimit: 10 }, grid: { color: colors.grid } },
        y: { title: { display: true, text: "IU", color: colors.muted }, ticks: { color: colors.muted }, grid: { color: colors.grid } },
      },
    },
  });
}

/* ═══════════════════════════════════════════════════
   FORECAST TAB — 7-day UV trend line chart
   ═══════════════════════════════════════════════════ */
function renderFCChart() {
  const canvas = $("fc-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const colors = chartThemeColors();

  const labels = [];
  const uvData = [];
  const cloudData = [];

  history.forEach(d => {
    labels.push(shortDay(d.date));
    uvData.push(d.uv_index_max ?? 0);
    cloudData.push(d.cloud_cover_mean ?? 0);
  });

  // Add forecast data if available
  if (forecast && forecast.uv_index != null) {
    labels.push("Tomorrow");
    uvData.push(forecast.uv_index);
    cloudData.push(forecast.cloud_cover ?? 0);
  }

  if (fcChart) fcChart.destroy();
  fcChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "UV Index",
          data: uvData,
          borderColor: "#e74c3c",
          backgroundColor: "rgba(231,76,60,0.12)",
          fill: true,
          tension: 0.4,
          pointRadius: 4,
          pointBackgroundColor: "#e74c3c",
          pointBorderColor: "#fff",
          pointBorderWidth: 2,
          yAxisID: "y",
        },
        {
          label: "Cloud Cover %",
          data: cloudData,
          borderColor: colors.muted,
          backgroundColor: "rgba(128,128,128,0.08)",
          fill: true,
          tension: 0.4,
          borderDash: [4, 3],
          pointRadius: 3,
          yAxisID: "y1",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: colors.text, font: { size: 11 }, usePointStyle: true, pointStyle: "circle" } },
      },
      scales: {
        x: { ticks: { color: colors.muted, font: { size: 10 } }, grid: { color: colors.grid } },
        y: { position: "left", title: { display: true, text: "UV Index", color: colors.muted }, ticks: { color: colors.muted }, grid: { color: colors.grid }, min: 0 },
        y1: { position: "right", title: { display: true, text: "Cloud %", color: colors.muted }, ticks: { color: colors.muted }, grid: { drawOnChartArea: false }, min: 0, max: 100 },
      },
    },
  });
}

/* ═══════════════════════════════════════════════════
   WEARABLE TAB — sensor UV timeseries chart
   ═══════════════════════════════════════════════════ */
function renderWRChart() {
  const canvas = $("wr-chart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const colors = chartThemeColors();

  // Use sensorState.rows if available
  if (!sensorState.rows || sensorState.rows.length === 0) return;

  // Sample down to ~100 points for performance
  const raw = sensorState.rows;
  const step = Math.max(1, Math.floor(raw.length / 100));
  const sampled = raw.filter((_, i) => i % step === 0);

  const labels = sampled.map(r => {
    const ts = r.timestamp_utc || r.timestamp || "";
    // Show just HH:MM if same day, otherwise date
    if (ts.includes("T")) return ts.split("T")[1].substring(0, 5);
    if (ts.length > 16) return ts.substring(11, 16);
    return ts.substring(0, 10);
  });
  const uvData = sampled.map(r => parseFloat(r.uv_index) || 0);
  const tempData = sampled.map(r => parseFloat(r.device_temperature_c) || 0);

  if (wrChart) wrChart.destroy();
  wrChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Sensor UV",
          data: uvData,
          borderColor: "#8e44ad",
          backgroundColor: "rgba(142,68,173,0.1)",
          fill: true,
          tension: 0.3,
          pointRadius: 0,
          borderWidth: 2,
          yAxisID: "y",
        },
        {
          label: "Temp °C",
          data: tempData,
          borderColor: "#e67e22",
          backgroundColor: "rgba(230,126,34,0.06)",
          fill: false,
          tension: 0.3,
          pointRadius: 0,
          borderWidth: 1.5,
          borderDash: [3, 2],
          yAxisID: "y1",
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: colors.text, font: { size: 11 }, usePointStyle: true, pointStyle: "circle" } },
      },
      scales: {
        x: { ticks: { color: colors.muted, font: { size: 9 }, maxTicksLimit: 8 }, grid: { color: colors.grid } },
        y: { position: "left", title: { display: true, text: "UV Index", color: colors.muted }, ticks: { color: colors.muted }, grid: { color: colors.grid }, min: 0 },
        y1: { position: "right", title: { display: true, text: "°C", color: colors.muted }, ticks: { color: colors.muted }, grid: { drawOnChartArea: false } },
      },
    },
  });
}

/* ═══════════════════════════════════════════════════
   HOME TAB — Mini UV sparkline in hero card
   ═══════════════════════════════════════════════════ */
function renderHomeSparkline() {
  const canvas = $("home-sparkline");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  // Use hourly timeline or historical data
  let labels = [];
  let data = [];

  if (hourlyTimeline.length) {
    hourlyTimeline.forEach(pt => {
      labels.push(pt.local_hour_label || "");
      data.push(pt.uv_index ?? 0);
    });
  } else if (history.length) {
    history.slice(-7).forEach(d => {
      labels.push(shortDay(d.date));
      data.push(d.uv_index_max ?? 0);
    });
  }

  if (data.length === 0) return;

  const accentColor = getComputedStyle(document.body).getPropertyValue("--accent").trim() || "#2ec4b6";

  if (homeSparkline) homeSparkline.destroy();
  homeSparkline = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [{
        data,
        borderColor: accentColor,
        backgroundColor: accentColor + "18",
        fill: true,
        tension: 0.4,
        pointRadius: 0,
        borderWidth: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: { display: false },
        y: { display: false, min: 0 },
      },
    },
  });
}
