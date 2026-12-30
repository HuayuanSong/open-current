// Market clocks always use UTC hour starts, including the repeated autumn hour.
const HOUR = 3600000;
const HOURS = 72;
const $ = id => document.getElementById("markets-" + id);
const formatter = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
const utc = time => formatter.format(time) + " UTC";
const euro = n => (n < 0 ? "−" : "") + "€" + Math.abs(n).toFixed(2);
const floorHour = time => Math.floor(time / HOUR) * HOUR;

export function hoursFor(zone, now) {
  const start = floorHour(now);
  const rows = new Map();
  let end = -Infinity;
  for (const [t, value] of zone.published || []) {
    if (Number.isSafeInteger(t) && t % HOUR === 0 && Number.isFinite(value)) {
      rows.set(t, { value, kind: "published" });
      end = Math.max(end, t);
    }
  }
  if (zone.eligible && Date.parse(zone.issuedAt) <= now && now < Date.parse(zone.expiresAt) && end >= start) {
    for (const [t, value] of zone.estimates || []) {
      if (t > end && Number.isFinite(value)) rows.set(t, { value, kind: "estimate" });
    }
  }
  return Array.from({length: HOURS}, (_, i) => {
    const time = start + i * HOUR;
    return { time, ...(rows.get(time) || {kind: "missing"}) };
  });
}

// Callout offsets keep separate bidding zones selectable at phone widths.
// Lines terminate at geographic coordinates, not at a country centroid.
const positions = {
  NO2: [36, 10], SE4: [73, 21], DK1: [34, 26], DK2: [56, 32], NL: [19, 43],
  BE: [17, 57], "DE-LU": [44, 51], PL: [85, 43], CZ: [68, 57], FR: [14, 77],
  CH: [35, 73], AT: [56, 71], HU: [86, 73], SI: [69, 89], "IT-North": [40, 91]
};
let markets, land, scale, selected = "DE-LU", selectedTime, start, initialized = false;
let series = {};
let markers = {};
let chartX;
const point = () => (selectedTime - start) / HOUR;

function drawLand() {
  const d3 = window.d3;
  const {clientWidth: width, clientHeight: height} = $("map");
  if (!width || !height || !markets) return;
  const projection = d3.geoMercator().center([10.3,52.3]).translate([width / 2,height / 2])
    .scale(Math.min(width / .412, height / .49));
  const svg = d3.select($("land")).attr("viewBox",`0 0 ${width} ${height}`);
  svg.selectAll("*").remove();
  if (land) svg.selectAll("path").data(land.features).join("path").attr("d", d3.geoPath(projection));
  for (const [key, zone] of Object.entries(markets.zones)) {
    const [x,y] = projection(zone.center);
    const [u,v] = positions[key];
    const dx = (u / 100 - .5) * Math.min(width, height * 1.26);
    const left = width / 2 + dx;
    markers[key].style.left = left + "px";
    svg.append("line").attr("x1",x).attr("y1",y).attr("x2",left).attr("y2",v*height/100);
    svg.append("circle").attr("cx",x).attr("cy",y).attr("r",2.5);
  }
}

function choose(id) {
  selected = id;
  $("zone").value = id;
  drawChart();
  inspect();
}

function controls() {
  const zones = Object.entries(markets.zones).sort((a,b) => a[1].label.localeCompare(b[1].label));
  $("zone").replaceChildren();
  $("pins").replaceChildren();
  markers = {};
  for (const [key, zone] of zones) {
    $("zone").add(new Option(`${zone.label} · ${key}`, key));
    const b = document.createElement("button");
    const [x,y] = positions[key];
    b.style.left = x + "%";
    b.style.top = y + "%";
    b.dataset.zone = key;
    b.append(key, document.createElement("b"));
    b.onclick = () => choose(key);
    markers[key] = b;
    $("pins").append(b);
  }
}

function setHour(i) {
  selectedTime = start + Math.max(0, Math.min(HOURS-1, i)) * HOUR;
  inspect();
}

function inspect() {
  const i = point();
  $("time").textContent = utc(selectedTime);
  $("hour").value = i;
  $("hour").setAttribute("aria-valuetext",utc(selectedTime));
  $("prev").disabled = i === 0;
  $("next").disabled = i === HOURS-1;
  let visible = 0;
  for (const [key, button] of Object.entries(markers)) {
    const {value, kind} = series[key][i];
    const valid = kind !== "missing";
    const text = markets.zones[key].label + " · " + (valid ? euro(value) + "/MWh · " + kind : "Unavailable");
    button.setAttribute("aria-label", text);
    button.title = text;
    button.setAttribute("aria-pressed", String(key === selected));
    button.dataset.kind = kind;
    button.style.background = valid ? scale(value) : "#f4f6f5";
    button.lastElementChild.textContent = valid ? Math.round(value) : "—";
    if (valid) visible++;
  }
  $("count").textContent = `${visible} of ${Object.keys(markers).length} zones available`;
  const row = series[selected][i];
  $("price").textContent = row.kind === "missing" ? "—" : euro(row.value) + "/MWh";
  $("source").dataset.kind = row.kind;
  $("source").textContent = {published:"Published",estimate:"Model estimate",missing:"Unavailable"}[row.kind];
  const cursor = $("cursor");
  if (cursor) cursor.setAttribute("transform",`translate(${chartX(i)},0)`);
}

function drawChart() {
  const d3 = window.d3;
  const rows = series[selected];
  if (!rows) return;
  const width = $("chart").clientWidth;
  if (!width) return;
  const svg = d3.select($("chart")).attr("viewBox",`0 0 ${width} 178`);
  svg.selectAll("*").remove();
  const values = rows.filter(r => Number.isFinite(r.value));
  const x = chartX = d3.scaleLinear().domain([0,HOURS-1]).range([40,width-10]);
  const y = d3.scaleLinear().domain([Math.min(0,d3.min(values, d=>d.value) ?? 0),
    Math.max(1,d3.max(values,d=>d.value) ?? 1)]).nice(4).range([145,15]);
  for (const tick of y.ticks(4)) {
    svg.append("line").attr("x1",40).attr("x2",width-10).attr("y1",y(tick)).attr("y2",y(tick))
      .attr("stroke",tick === 0 ? "#a5bbb5" : "#e2eae5");
    svg.append("text").attr("x",34).attr("y",y(tick)+4).attr("text-anchor","end").text(tick);
  }
  for (const i of [0,24,48,71]) {
    const t = new Date(rows[i].time);
    svg.append("text").attr("x",x(i)).attr("y",166).attr("text-anchor",i===0?"start":i===71?"end":"middle")
      .text(d3.utcFormat(width < 360 ? "%d %b" : "%d %b %Hh")(t));
  }
  for (const kind of ["published","estimate"]) {
    const color = kind === "estimate" ? "#225fba" : "#133f34";
    const line = d3.line().defined((d,i) => d.kind === kind ||
      (kind === "estimate" && d.kind === "published" && rows[i+1]?.kind === kind))
      .x((d,i)=>x(i)).y(d=>y(d.value));
    svg.append("path").attr("d",line(rows)).attr("stroke",color).attr("fill","none")
      .attr("stroke-width",2.4).attr("stroke-dasharray",kind === "estimate" ? "5 4" : null);
    rows.forEach((row,i)=>{
      if (row.kind !== kind || (rows[i-1]?.kind === kind && rows[i+1]?.kind === kind)) return;
      svg.append("circle").attr("cx",x(i)).attr("cy",y(row.value)).attr("r",2.8).attr("fill",color);
    });
  }
  svg.append("line").attr("id","markets-cursor").attr("y1",7).attr("y2",147)
    .attr("stroke","#38645b").attr("stroke-width",1.3).attr("transform",`translate(${x(point())},0)`);
  svg.on("pointerdown pointermove", event => {
    if (event.type === "pointermove" && !event.buttons) return;
    setHour(Math.round(x.invert(d3.pointer(event)[0])));
  });
  for (const [id, best] of [["low", d3.least], ["high", d3.greatest]]) {
    const button = $(id);
    const item = best(values, d=>d.value);
    button.disabled = !item;
    button.querySelector("strong").textContent = item ? euro(item.value) : "—";
    button.querySelector("small").textContent = item ? utc(item.time) + (item.kind==="estimate"?" · Estimate":"") : "No available hours";
    button.onclick = () => { if (item) setHour(rows.indexOf(item)); };
  }
  const zone = markets.zones[selected];
  const hasEstimates = rows.some(r => r.kind === "estimate");
  const lines = [`${values.length} of 72 hours available.`];
  if (hasEstimates) lines.push(`Forecast issued ${utc(Date.parse(zone.issuedAt))}.`);
  else if (!zone.eligible) lines.push("Only published prices are shown while the model is under review.");
  else lines.push("Waiting for a fresh forecast.");
  if (zone.performance?.hours >= 24) {
    lines.push(`Live mean absolute error is ${euro(zone.performance.mae)}/MWh over ${zone.performance.hours.toLocaleString("en-GB")} matched forecast hours.`);
  }
  $("note").textContent = lines.join(" ");
}

function init() {
  initialized = true;
  scale = window.d3.scaleLinear().domain([0,100,200]).range(["#86d5b6","#f3eeb4","#f8a887"]).clamp(true);
  $("zone").onchange = e => choose(e.target.value);
  $("hour").oninput = e => setHour(+e.target.value);
  $("prev").onclick = () => setHour(point()-1);
  $("next").onclick = () => setHour(point()+1);
  $("now").onclick = () => setHour(0);
  new ResizeObserver(() => {drawLand(); drawChart();}).observe($("map"));
  new ResizeObserver(drawChart).observe($("chart"));
  fetch("data/europe.geojson").then(r=>r.json()).then(data=>{land=data;drawLand();}).catch(()=>{});
}

export function updateMarkets(data, now = Date.now()) {
  if (!$("content")) return;
  if (!data || !Object.keys(data.zones || {}).length) {
    markets = null;
    series = {};
    $("message").textContent = "The price outlook is temporarily unavailable.";
    $("message").hidden = false;
    $("content").hidden = true;
    return;
  }
  const following = !selectedTime || start === selectedTime;
  const changed = !markets || Object.keys(data.zones).join() !== Object.keys(markets.zones).join();
  markets = data;
  start = floorHour(now);
  if (following || selectedTime < start || selectedTime >= start + HOURS*HOUR) selectedTime = start;
  series = Object.fromEntries(Object.entries(markets.zones).map(([k,z])=>[k,hoursFor(z,now)]));
  $("message").hidden = true;
  $("content").hidden = false;
  if (!initialized) init();
  if (changed) controls();
  drawLand();
  choose(series[selected] ? selected : Object.keys(series)[0]);
}
