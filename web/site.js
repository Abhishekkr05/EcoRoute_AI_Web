"use strict";

const page = document.body.dataset.page;
const select = id => document.getElementById(id);
const status = select("status");
const form = select("controls");
const endpoint = "/api/v1";
const format = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const num = value => format.format(value);
const fixedHour = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const when = value => fixedHour.format(new Date(value));
const dateTime = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const escape = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[char]);
let cachedNetwork;
const drawing = new Map();

async function request(path, body) {
  const response = await fetch(endpoint + path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const message = typeof error.detail === "string" ? error.detail : "Check the inputs and try again.";
    throw new Error(message);
  }
  return response.json();
}

function network() {
  if (!cachedNetwork) {
    cachedNetwork = request("/optimize/network-graph").catch(error => {
      cachedNetwork = undefined;
      throw error;
    });
  }
  return cachedNetwork;
}

function statusText(text, isError = false) {
  status.textContent = text;
  status.classList.toggle("error", isError);
}

function table(id, headings, rows) {
  const header = headings.map(column => `<th scope="col">${escape(column)}</th>`).join("");
  const body = rows.map(row => "<tr>" + row.map((cell, index) => index === 0
    ? `<th scope="row">${escape(cell)}</th>`
    : `<td>${escape(cell)}</td>`).join("") + "</tr>").join("");
  select(id).innerHTML = `<div class="table-wrap" tabindex="0"><table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function stats(id, entries) {
  select(id).innerHTML = entries.map(([label, val, detail]) => `<article class="card stat">
    <small>${escape(label)}</small><strong>${escape(val)}</strong><p>${escape(detail)}</p>
  </article>`).join("");
}

function routeTable(id, routes) {
  table(id, ["Route", "Time (min)", "Distance (km)", "PM2.5 exposure*", "CO₂ (kg)", "Path"],
    routes.map(([label, r]) => [label, num(r.minutes), num(r.distance_km), num(r.pm25_exposure),
      num(r.co2_kg), r.path.join(" → ")]));
  select(id).insertAdjacentHTML("beforeend", '<p class="sub">*Cumulative PM2.5 exposure in µg·min/m³. CO₂ is modeled tailpipe emissions.</p>');
}

function paint(id, render) {
  const canvas = select(id);
  function draw() {
    const { width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const context = canvas.getContext("2d");
    context.scale(scale, scale);
    render(context, width, height);
  }
  drawing.set(id, draw);
  draw();
}

window.addEventListener("resize", () => drawing.forEach(draw => draw()));

function line(ctx, seq, color, width) {
  if (!seq.length) return;
  ctx.beginPath();
  ctx.moveTo(...seq[0]);
  for (const point of seq.slice(1)) ctx.lineTo(...point);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

function dot(ctx, [x,y], radius, color) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
}

function map(graph, baseline, selected, dark = false) {
  const canvas = select("map");
  const selectedPath = selected?.path || [];
  const baselinePath = baseline?.path || [];
  canvas.setAttribute("aria-label", [
    baselinePath.length && "Fastest: " + baselinePath.join(", "),
    selectedPath.length && "Highlighted: " + selectedPath.join(", ")
  ].filter(Boolean).join(". ") || "EcoRoute demonstration road network.");
  paint("map", (ctx,w,h) => {
    ctx.fillStyle = dark ? "#183d32" : "#edf4e9";
    ctx.fillRect(0,0,w,h);
    const entries = Object.entries(graph.nodes);
    const lat = entries.map(([, coord]) => coord[0]);
    const lon = entries.map(([, coord]) => coord[1]);
    const extent = [Math.min(...lat), Math.max(...lat), Math.min(...lon), Math.max(...lon)];
    const longitudeScale = Math.cos((extent[0]+extent[1]) * Math.PI / 360);
    const projected = (a,b) => [b * longitudeScale, -a];
    const center = projected((extent[0]+extent[1])/2, (extent[2]+extent[3])/2);
    const s = Math.min((w - 36) / ((extent[3]-extent[2]) * longitudeScale), (h - 56) / (extent[1]-extent[0]));
    const points = Object.fromEntries(entries.map(([name,coord]) => {
      const p = projected(...coord);
      return [name, [(p[0]-center[0])*s+w/2, (p[1]-center[1])*s+h/2]];
    }));
    for (let x=13; x<w; x+=23) for (let y=13; y<h; y+=23) dot(ctx,[x,y],.8,dark ? "#416154" : "#c4d4c5");
    for (const edge of graph.edges) {
      if (edge.origin < edge.destination) line(ctx,[points[edge.origin],points[edge.destination]],dark ? "#5d7b6d" : "#a9beb1",2);
    }
    if (baselinePath.length) line(ctx, baselinePath.map(name => points[name]), dark ? "#f0bb62" : "#b87920", 5);
    if (selectedPath.length) line(ctx, selectedPath.map(name => points[name]), dark ? "#dcf684" : "#157352", 4);
    for (const p of Object.values(points)) dot(ctx,p,2.5,dark ? "#95af9e" : "#6f9182");
    for (const name of ["North Hub","South Hub","Expressway","Sanctuary","CBD"]) dot(ctx, points[name], 4, dark ? "#dcf5e0" : "#41675a");
    const ends = selectedPath.length ? [selectedPath[0], selectedPath.at(-1)] : [];
    const labels = [...new Set([...ends, "North Hub", "South Hub", "Expressway", "Sanctuary", "CBD"])];
    ctx.font = "600 11px system-ui";
    for (const name of labels) {
      const [x,y] = points[name];
      if (ends.includes(name)) dot(ctx, [x,y], 5, dark ? "#dcf684" : "#126146");
      const dx = x + 9 + ctx.measureText(name).width > w - 5 ? x - ctx.measureText(name).width - 8 : x + 8;
      const dy = name === "North Hub" ? y - 8 : y + 4;
      ctx.lineWidth = 3;
      ctx.strokeStyle = dark ? "#183d32" : "#edf4e9";
      ctx.strokeText(name,dx,dy);
      ctx.fillStyle = dark ? "#f3f7e9" : "#21453b";
      ctx.fillText(name,dx,dy);
    }
    ctx.fillStyle = dark ? "#ddeee1" : "#315346";
    ctx.font = "700 11px system-ui";
    ctx.fillText("↑ N",w-31,20);
    if (!dark && baselinePath.length) {
      line(ctx, [[11,h-13],[28,h-13]], "#b87920", 3);
      ctx.fillText("Fastest",33,h-9);
      line(ctx, [[86,h-13],[103,h-13]], "#157352", 3);
      ctx.fillText("Selected",109,h-9);
    }
  });
}

function plot(id, { series, maxX, maxY, xLabel, yLabel, xTick, ticks = 4 }) {
  paint(id, (ctx,w,h) => {
    const x0 = 49, right = w-14, top = 33, bottom = h-40;
    const px = val => x0 + val / maxX * (right-x0);
    const py = val => bottom - val / maxY * (bottom-top);
    ctx.fillStyle = "#f4f7ef";
    ctx.fillRect(0,0,w,h);
    ctx.font = "11px system-ui";
    ctx.fillStyle = "#405b50";
    ctx.fillText(yLabel,9,17);
    ctx.textAlign = "right";
    for (let i=0; i<=4; i++) {
      const y = maxY*i/4;
      line(ctx,[[x0,py(y)],[right,py(y)]],"#d8e3d7",1);
      ctx.fillStyle = "#405b50";
      ctx.fillText(num(y),x0-7,py(y)+4);
    }
    ctx.textAlign = "center";
    for (let i=0; i<ticks; i++) {
      const x = maxX * i / Math.max(1,ticks-1);
      ctx.fillText(xTick(x),px(x),bottom+15);
    }
    ctx.fillText(xLabel,(x0+right)/2,h-7);
    for (const entry of series) {
      const points = entry.data.map(([x,y]) => [px(x),py(y)]);
      line(ctx,points,entry.color,2.8);
      for (const point of points) dot(ctx,point,points.length > 12 ? 2.3 : 4,entry.color);
    }
    ctx.textAlign = "left";
    let legend = Math.max(x0,w - 14 - series.length*88);
    for (const entry of series) {
      dot(ctx,[legend,14],4,entry.color);
      ctx.fillStyle="#29483c";
      ctx.fillText(entry.label,legend+8,18);
      legend+=88;
    }
  });
}

function tripData(data) {
  return {
    origin: data.origin, destination: data.destination, vehicle: data.vehicle,
    hour: Number(data.hour), time_detour_pct: Number(data.time_detour_pct),
    distance_detour_pct: Number(data.distance_detour_pct)
  };
}

async function overview() {
  const [graph,result] = await Promise.all([network(),request("/optimize/constrained",{})]);
  map(graph,result.fastest,result.selected,true);
  stats("overview-stats",[
    ["Lower-exposure trip", num(result.selected.minutes)+" min","North Hub → South Hub"],
    ["Exposure reduction", num(result.selected.exposure_saved_pct)+"%","Compared with the fastest route"],
    ["Extra travel time", "+"+num(result.selected.extra_minutes)+" min","Within the 40% detour limit"]
  ]);
}

async function forecastPage(data) {
  const query = data.station ? "?" + new URLSearchParams({ station:data.station }) : "";
  const [result,metrics] = await Promise.all([
    request("/forecast/air-quality"+query,{ hours:Number(data.hours) }),request("/model/metrics")
  ]);
  const rows = result.forecast;
  stats("forecast-stats",[
    ["First-hour PM2.5",num(rows[0].pm25)+" µg/m³",dateTime.format(new Date(rows[0].timestamp))+" IST"],
    ["First-hour PM10",num(rows[0].pm10)+" µg/m³",result.station || "Delhi demo background"],
    ["Forecast length",rows.length+" h","Ends at "+when(rows.at(-1).timestamp)+" IST"]
  ]);
  plot("forecast-chart",{
    series:[
      {label:"PM2.5",color:"#147855",data:rows.map((r,i)=>[i,r.pm25])},
      {label:"PM10",color:"#a15e16",data:rows.map((r,i)=>[i,r.pm10])}
    ],
    maxX:Math.max(1,rows.length-1),maxY:Math.max(40,Math.ceil(Math.max(...rows.map(r=>r.pm10))/40)*40),
    xTick:x=>when(rows[Math.round(x)].timestamp),xLabel:"Forecast time (IST)",yLabel:"µg/m³",ticks:rows.length===1?1:4
  });
  table("forecast-table",["Time (IST)","PM2.5 (µg/m³)","PM10 (µg/m³)","Temperature (°C)","Humidity (%)","Wind (km/h)","Rain (mm)"],
    rows.map(r=>[dateTime.format(new Date(r.timestamp)),num(r.pm25),num(r.pm10),num(r.temperature),num(r.humidity),num(r.wind),num(r.rain)]));
  table("metrics",["Target","Method","MAE","RMSE","R²","MAPE (%)"],
    Object.entries(metrics.targets).flatMap(([target,items])=>
      [["persistence","Last reading"],["moving_average_24h","24-hour average"],["ridge","Ridge"],["xgboost","XGBoost"]]
        .map(([key,label])=>[target==="pm25"?"PM2.5":"PM10",label,num(items[key].mae),num(items[key].rmse),num(items[key].r2),num(items[key].mape_pct)])));
}

async function integrationPage(data) {
  const [graph,result,stationData] = await Promise.all([
    network(),request("/routes/compare-corridors?"+new URLSearchParams({hour:data.hour,vehicle:data.vehicle})),
    request("/forecast/monitoring-stations?"+new URLSearchParams({hour:data.hour}))
  ]);
  routeTable("corridors",Object.entries(result.corridors));
  map(graph,null,result.corridors[data.corridor]);
  table("stations",["Station","PM2.5","PM10","°C","RH (%)","Wind (km/h)","Rain (mm)"],
    stationData.stations.map(s=>[s.name,num(s.pm25),num(s.pm10),num(s.temperature),num(s.humidity),num(s.wind),num(s.rain)]));
  const route=result.corridors[data.corridor];
  select("segments-title").textContent="Road segments · "+data.corridor;
  table("segments",["Segment","km","min","Speed (km/h)","Congestion (%)","PM2.5 (µg/m³)","PM10 (µg/m³)","°C","Humidity (%)","Wind (km/h)","Wind direction (°)","Rain (mm)","PM2.5 exposure","CO₂ (kg)"],
    route.segments.map((s,i)=>[route.path[i]+" → "+route.path[i+1],num(s.distance_km),num(s.minutes),num(s.speed_kmh),
      num(s.congestion_fraction*100),num(s.pm25),num(s.pm10),num(s.temperature),num(s.humidity),num(s.wind),num(s.direction),
      num(s.rain),num(s.pm25_exposure),num(s.co2_kg)]));
}

async function optimizerPage(data) {
  const [graph,result]=await Promise.all([network(),request("/optimize/constrained",tripData(data))]);
  const route=result.selected;
  stats("optimizer-stats",[
    ["Exposure reduction",num(route.exposure_saved_pct)+"%","Against the fastest route"],
    ["Travel time",num(route.minutes)+" min","Limit "+num(result.limits.minutes)+" min"],
    ["Distance",num(route.distance_km)+" km","Limit "+num(result.limits.distance_km)+" km"]
  ]);
  map(graph,result.fastest,route);
  plot("pareto",{
    series:[{label:"Feasible",color:"#147855",data:result.frontier.map(r=>[r.minutes,r.pm25_exposure])}],
    maxX:Math.max(10,Math.ceil(Math.max(...result.frontier.map(r=>r.minutes))/5)*5),
    maxY:Math.max(100,Math.ceil(result.fastest.pm25_exposure/100)*100),xTick:num,xLabel:"Travel time (min)",yLabel:"PM2.5 exposure"
  });
  routeTable("optimized-table",[["Fastest",result.fastest],["Lowest exposure within limits",route]]);
  const same = route.path.join()===result.fastest.path.join();
  select("optimizer-note").textContent=(same ? "The fastest path also has the lowest exposure under these limits. " : "")
    + result.eligible_count+" of "+result.candidate_count+" paths meet both limits.";
}

async function recommendPage(data) {
  const weights=Object.fromEntries(["minutes","pm25_exposure","co2_kg"].map(key=>[key,Number(data[key])]));
  if (!Object.values(weights).some(Boolean)) throw new Error("Set at least one priority above zero.");
  const [graph,result]=await Promise.all([network(),request("/recommendations",{ ...tripData(data),weights })]);
  const preferred=result.preferred;
  select("preferred").innerHTML=`<article class="card pad preferred"><div><h2>Your recommended route</h2>
    <p class="sub">${escape(preferred.path.join(" → "))}</p>
    <p>${num(preferred.minutes)} min · ${num(preferred.distance_km)} km · ${num(preferred.pm25_exposure)} µg·min/m³ · ${num(preferred.co2_kg)} kg CO₂</p>
    <p class="sub">${result.eligible_count} of ${result.candidate_count} paths meet both limits. Multiple profiles can choose the same path.</p>
    </div><button type="button" class="primary" id="highlight-preferred">Show recommendation</button></article>`;
  const names={fastest:"Fastest",low_pollution:"Low pollution",low_emission:"Low emission",balanced:"Balanced"};
  select("profiles").innerHTML=Object.entries(result.profiles).map(([key,r])=>
    `<button class="card profile" type="button" data-profile="${key}" aria-pressed="false">
    <h3>${names[key]}</h3><dl><dt>Time</dt><dd>${num(r.minutes)} min</dd>
    <dt>Distance</dt><dd>${num(r.distance_km)} km</dd><dt>PM2.5 exposure*</dt><dd>${num(r.pm25_exposure)}</dd>
    <dt>Tailpipe CO₂</dt><dd>${num(r.co2_kg)} kg</dd></dl><small>Show route →</small></button>`).join("")
    + '<p class="sub">*PM2.5 exposure in µg·min/m³</p>';
  const buttons=[...document.querySelectorAll("[data-profile]")];
  const caption=select("map").parentElement.querySelector(".sub");
  const show=(route,label)=>{
    map(graph,result.profiles.fastest,route);
    caption.textContent=label+" · "+route.path.join(" → ");
  };
  for (const button of buttons) button.addEventListener("click",()=>{
    buttons.forEach(b=>b.setAttribute("aria-pressed",b===button));
    show(result.profiles[button.dataset.profile], names[button.dataset.profile]);
  });
  select("highlight-preferred").onclick=()=>{
    buttons.forEach(b=>b.setAttribute("aria-pressed","false"));
    show(preferred,"Your recommendation");
  };
  show(preferred,"Your recommendation");
}

const runners={overview,forecast:forecastPage,integration:integrationPage,optimizer:optimizerPage,recommend:recommendPage};
async function update() {
  const submit=form?.querySelector('button[type="submit"]');
  if (submit) submit.disabled=true;
  statusText("Updating results…");
  try {
    await runners[page](form ? Object.fromEntries(new FormData(form)) : {});
    statusText("");
  } catch (error) {
    statusText(error.message, true);
  } finally {
    if (submit) submit.disabled=false;
  }
}

async function start() {
  if (form?.elements.origin) {
    const nodes=await request("/optimize/nodes");
    for (const field of ["origin","destination"]) {
      for (const name of Object.keys(nodes)) form.elements[field].add(new Option(name,name));
    }
    form.elements.origin.value="North Hub";
    form.elements.destination.value="South Hub";
  }
  form?.addEventListener("submit",event=>{ event.preventDefault(); update(); });
  for (const slider of document.querySelectorAll('input[type="range"]')) {
    slider.addEventListener("input",()=>{ slider.parentElement.querySelector("output").value=slider.value; });
  }
  await update();
}
start().catch(error=>statusText(error.message,true));
