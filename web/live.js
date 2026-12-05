"use strict";

const element = id => document.getElementById(id);
const landmarks = [
  ["India Gate, New Delhi", 28.6129, 77.2295],
  ["Noida Sector 18 Metro", 28.5709, 77.3261],
  ["IFFCO Chowk, Gurugram", 28.4722, 77.0726],
  ["Vaishali Metro, Ghaziabad", 28.6499, 77.3398],
  ["Old Faridabad Metro", 28.412, 77.3091],
  ["Knowledge Park II, Greater Noida", 28.4555, 77.5039],
  ["Sonipat Junction", 28.9958, 77.0207],
];

function setLandmark(prefix, initial) {
  const select = element(prefix + "-place");
  select.add(new Option("Custom coordinates", ""));
  landmarks.forEach(([name], index) => select.add(new Option(name, String(index))));
  function apply() {
    if (select.value === "") return;
    const [, latitude, longitude] = landmarks[Number(select.value)];
    element(prefix + "-lat").value = latitude;
    element(prefix + "-lon").value = longitude;
  }
  select.value = String(initial);
  select.addEventListener("change", apply);
  for (const part of ["lat", "lon"]) {
    element(prefix + "-" + part).addEventListener("input", () => { select.value = ""; });
  }
  apply();
}

setLandmark("origin", 0);
setLandmark("destination", 1);

const colors = { clean: "#16734d", fast: "#ad6500", other: "#477184" };
const map = window.L ? L.map("live-map").setView([28.61, 77.22], 10) : null;
const layer = map ? L.featureGroup().addTo(map) : null;
if (map) {
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
  }).addTo(map);
} else {
  element("live-map").hidden = true;
  element("map-fallback").hidden = false;
}

const form = element("live-form");
const status = element("live-status");
const results = element("live-results");
const table = element("live-table");
const format = (value, digits = 1) => value == null ? "Unavailable" : value.toFixed(digits);
const point = prefix => ({
  latitude: element(prefix + "-lat").valueAsNumber,
  longitude: element(prefix + "-lon").valueAsNumber,
});

function routeColor(route, clean, fast) {
  if (route.id === clean) return colors.clean;
  if (route.id === fast) return colors.fast;
  return colors.other;
}

function render(data) {
  const clean = data.profiles.low_pollution;
  const fast = data.profiles.fastest;
  const when = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short",
  }).format(new Date(data.departure_utc));
  const traffic = data.traffic_aware
    ? "TomTom traffic-aware ETAs"
    : "OSRM road ETAs without live traffic" + (data.vehicle === "motorcycle" ? " (car routing profile)" : "");
  const coverage = data.candidates.some(route => route.adjusted_time_pct > 0)
    ? "See AOD/PBL coverage for each route."
    : "AOD/PBL adjustment unavailable. Routes use the baseline CAMS PM2.5 forecast.";
  const savings = clean.exposure_saved_pct > 0
    ? " It reduces estimated exposure by " + format(clean.exposure_saved_pct) + "% versus the fastest route."
    : "";
  status.textContent = when + " IST · " + traffic + " · " + coverage;
  element("live-summary").textContent =
    "Route " + clean.id + " has the lowest estimated exposure within your limits." + savings;

  let cleanLine;
  for (const route of data.candidates) {
    const tags = Object.entries({
      "Fastest": fast.id, "Lowest exposure": clean.id, "Lowest CO₂": data.profiles.low_emission.id,
      "Balanced": data.profiles.balanced.id,
    }).filter(([, id]) => id === route.id).map(([label]) => label);
    if (route.minutes > data.limits.minutes || route.distance_km > data.limits.distance_km) {
      tags.push("Outside detour limits");
    }
    const label = "Route " + route.id + (tags.length ? " · " + tags.join(", ") : "");
    const row = table.insertRow();
    const title = document.createElement("th");
    title.scope = "row";
    title.textContent = label;
    title.style.borderInlineStart = "4px solid " + routeColor(route, clean.id, fast.id);
    row.appendChild(title);
    for (const value of [
      format(route.minutes) + " min", format(route.distance_km) + " km", format(route.pm25_exposure),
      format(route.mean_pm25_ug_m3), format(route.mean_pbl_height_m, 0), format(route.mean_aod_550, 2),
      format(route.adjusted_time_pct, 0) + "%", format(route.co2_kg, 2),
    ]) row.insertCell().textContent = value;
    if (layer) {
      const line = L.polyline(route.geometry, {
        color: routeColor(route, clean.id, fast.id), weight: route.id === clean.id ? 6 : 4, opacity: 0.86,
      }).bindTooltip(label).addTo(layer);
      if (route.id === clean.id) cleanLine = line;
    }
  }
  if (layer) {
    cleanLine.bringToFront();
    const chosen = data.candidates.find(route => route.id === clean.id);
    L.circleMarker(chosen.geometry[0], {radius: 6}).bindTooltip("Start").addTo(layer);
    L.circleMarker(chosen.geometry.at(-1), {radius: 6}).bindTooltip("Destination").addTo(layer);
    map.fitBounds(layer.getBounds(), {padding: [24, 24], maxZoom: 16});
  }
  results.hidden = false;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  results.hidden = true;
  table.replaceChildren();
  if (layer) layer.clearLayers();
  status.classList.remove("error");
  status.textContent = "Getting road alternatives and hourly forecasts…";
  try {
    const response = await fetch("/api/v1/live/routes", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        origin: point("origin"),
        destination: point("destination"),
        time_detour_pct: element("time-limit").valueAsNumber,
        distance_detour_pct: element("distance-limit").valueAsNumber,
        vehicle: element("vehicle").value,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail :
        data.detail?.[0]?.msg || "Could not compare routes. Try again shortly.");
    }
    render(data);
  } catch (error) {
    results.hidden = true;
    if (layer) layer.clearLayers();
    status.classList.add("error");
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
