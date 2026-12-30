import {
  forecastState,
  priceSeries,
  expired,
  chartSeries,
  forecastStats,
  forecastTransition,
  rangeUndercoverage,
  viewPayload,
  matchedObservationCount,
  isolatedPoints,
  HOUR,
  usable,
} from "./forecast-model.js?v=11fecfe394a9";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const d3 = window.d3;
const previousToggle = $("#forecast-previous-toggle");
const state = {
  area: "DK2",
  target: $('[data-forecast-target="price"]') && new URLSearchParams(location.search).get("forecast") === "price"
    ? "price" : "wind",
  view: "outlook",
  comparisonModel: "auto",
  showPrevious: false,
  range: true,
  explainLead: 24,
};
try {
  state.range = localStorage.getItem("open-current-prediction-range") !== "off";
} catch {}
const names = {
  price: "Wholesale price",
  wind: "Wind generation",
  solar: "Solar generation",
  load: "Electricity demand",
};
const windLabels = {current: "Current wind model", previous: "Previous wind model"};
let payload = null;
let activeIndex = 0;
const utcFormatter = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});

function utc(value) {
  return utcFormatter.format(new Date(value)) + " UTC";
}

function hourInterval(value) {
  const end = new Date(value);
  const start = new Date(+end - HOUR);
  return utcFormatter.formatRange(start, end) + " UTC · hourly average";
}

function power(value) {
  if (!usable(value)) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(2)} GW`;
  return `${Math.round(value)} MW`;
}

function text(selector, value) {
  $(selector).textContent = value;
}

function hasPredictionRange(point) {
  return usable(point.lower) && usable(point.upper);
}

function stat(label, value, note) {
  const element = document.createElement("div");
  for (const [tag, className, content] of [
    ["span", "metric-label", label],
    ["strong", "", value],
    ["span", "muted", note],
  ]) {
    const child = document.createElement(tag);
    child.className = className;
    child.textContent = content;
    element.append(child);
  }
  return element;
}

function comparisonPreference() {
  if (!previousToggle) return state.comparisonModel;
  if (!state.showPrevious) return "current";
  return payload?.windComparison?.[state.area]?.comparison ? state.comparisonModel : "previous";
}

const euro = (value) => usable(value) ? `€${value.toFixed(2)}/MWh` : "—";

function renderPrices() {
  const comparing = state.view === "comparison";
  const { points, available, issuedAt } = priceSeries(payload?.prices, state.area, comparing);
  const published = available.filter(p => usable(p.observed));
  const estimated = available.some(p => usable(p.predicted));
  const hasRange = points.some(hasPredictionRange);
  const ready = available.length > 0;
  let status = "Waiting for complete day-ahead prices.";
  if (comparing) {
    status = ready ? `Trial forecast issued ${utc(issuedAt)} · ${available.length} matched hours`
      : "Waiting for the next auction to compare prices.";
  } else if (ready) {
    status = `Day-ahead prices available until ${utc(published.at(-1).time + HOUR)}`;
    if (estimated) status += ` · Forecast issued ${utc(issuedAt)}`;
  }
  $("#forecast-status").dataset.status = ready || comparing ? "ready" : "unavailable";
  text("#forecast-status", status);
  text('[data-forecast-view="outlook"]', estimated && !comparing ? "72-hour outlook" : "Day-ahead prices");
  text("#forecast-observed-label", "Published");
  text("#forecast-predicted-label", "Model estimate");
  $("#forecast-predicted-label").parentElement.hidden = !estimated;
  $("#forecast-predicted-label").parentElement.classList.remove("wind-previous");
  for (const id of ["previous-key", "previous-option", "comparison-model", "comparison-note", "explanation"]) {
    $(`#forecast-${id}`).hidden = true;
  }
  $("#wind-matched-detail").hidden = true;
  $(".forecast-options").hidden = !hasRange;
  $("#forecast-range-key").hidden = !(state.range && hasRange);
  $("#forecast-range-key").classList.remove("wind-previous");
  $("#forecast-range-toggle").checked = state.range;
  $("#forecast-range-toggle").disabled = !hasRange;
  text(".range-action", "Show prediction range");
  text("#forecast-range-label", "Prediction range");
  $("#forecast-range-target").hidden = !hasRange;
  text("#forecast-range-target", "80% coverage target");
  $("#forecast-empty").hidden = ready;
  text("#forecast-empty", comparing ? "Comparisons appear once auction results are published."
    : "No upcoming full hours are available for this region.");
  const stats = $("#forecast-stats");
  stats.replaceChildren();
  if (ready) {
    const value = p => p.observed ?? p.predicted;
    const extreme = (label, point) => stat(label, euro(value(point)),
      utc(point.time) + (estimated && !comparing ? (usable(point.observed) ? " · Published" : " · Estimate") : ""));
    const summary = comparing
      ? stat("Mean absolute error", euro(d3.mean(available, p => Math.abs(p.predicted - p.observed))), "Matched hours only")
      : stat("Average price", euro(d3.mean(available, value)), `${available.length} hourly prices`);
    stats.append(extreme("Cheapest hour", d3.least(available, value)),
      extreme("Most expensive hour", d3.greatest(available, value)), summary);
  }
  const note = $("#forecast-range-note");
  note.classList.remove("undercoverage", "uncalibrated");
  note.textContent = comparing
    ? "Only estimates saved before the auction are compared with published prices."
    : estimated ? "Dashed prices are model estimates beyond the latest auction."
    : "The 72-hour model is in testing. Only published auction prices are shown here.";
  if (points.length !== available.length) note.textContent += " Gaps indicate missing hours.";
  text("#forecast-timing", "Hourly wholesale prices in EUR/MWh, excluding taxes and grid charges. Times mark hour starts in UTC.");
  text("#forecast-download", "Download prices ↓");
  $("#forecast-download").disabled = !ready;
  draw(ready ? { issuedAt } : null, points);
}

function render() {
  $$("[data-forecast-area]").forEach((button) =>
    button.setAttribute(
      "aria-pressed",
      String(button.dataset.forecastArea === state.area),
    ),
  );
  $$("[data-forecast-target]").forEach((button) =>
    button.setAttribute(
      "aria-pressed",
      String(button.dataset.forecastTarget === state.target),
    ),
  );
  $$("[data-forecast-view]").forEach((button) =>
    button.setAttribute(
      "aria-pressed",
      String(button.dataset.forecastView === state.view),
    ),
  );
  if (state.target === "price") return renderPrices();
  text('[data-forecast-view="outlook"]', "48-hour outlook");
  if ($("#forecast-observed-label")) text("#forecast-observed-label", "Observed");
  text("#forecast-download", "Download forecast ↓");
  if ($("#forecast-predicted-label")) $("#forecast-predicted-label").parentElement.hidden = false;
  $(".forecast-options").hidden = false;
  const preference = comparisonPreference();
  const selectedPayload = viewPayload(payload, state.area, state.target, state.view, preference);
  const comparing = state.view === "comparison";
  const previousKey = $("#forecast-previous-key");
  const selectedModel = comparing ? selectedPayload?.comparisonSource : null;
  const showBoth = Boolean(previousKey && selectedPayload?.alternateComparison && (!previousToggle || state.showPrevious));
  const { record, points } = chartSeries(payload, state.area, state.target, state.view, preference, showBoth);
  const status = comparing ? (record ? "ready" : "unavailable") : forecastState(selectedPayload);
  $("#forecast-status").dataset.status = status;
  if (comparing) {
    const label = selectedPayload?.comparisonSource ? windLabels[selectedPayload.comparisonSource] + " · " : "";
    text("#forecast-status", record
      ? `${label}Forecast issued ${utc(record.issuedAt)}`
      : `${label}Waiting for observed outcomes to compare.`);
  } else if (!selectedPayload?.latest) {
    text(
      "#forecast-status",
      "The next forecast is waiting for complete source data.",
    );
  } else {
    const missing = selectedPayload.latest.quality?.[state.area]?.filledInputHours || 0;
    const label = expired(selectedPayload.latest) ? "Update delayed · Forecast expired · Issued"
      : status === "delayed" ? "Update delayed · Last forecast" : "Forecast issued";
    text(
      "#forecast-status",
      `${selectedPayload.windUpdatePending ? "Previous wind model · " : ""}${label} ${utc(selectedPayload.latest.issuedAt)}${missing ? ` · ${missing} missing input hours filled from earlier readings` : ""}`,
    );
    if (selectedPayload.currentWindExpired) $("#forecast-status").append(" · Current wind model expired");
  }
  if (!comparing && state.target === "wind" && selectedPayload?.lastAttempt?.status === "waiting-for-source-hour") {
    $("#forecast-status").append(" · Waiting for the next complete source hour");
  }
  if (!comparing && state.target === "wind" && selectedPayload?.waitingForWeather?.includes(state.area)) {
    $("#forecast-status").append(" · Waiting for regional weather inputs");
  }
  const trialNote = $("#weather-trial-status");
  if (trialNote) {
    const trial = payload?.weatherTrialCoverage;
    trialNote.hidden = !trial;
    if (trial) trialNote.textContent = `October weather trial · ${trial.issuedOrigins} of ${trial.scheduledOrigins} planned forecasts issued. ` +
      (trial.coverageReachable ? `Its coverage threshold is ${trial.requiredIssues} issues.` :
        `At most ${trial.maximumPossibleIssues} can still be issued in total. The ${trial.requiredIssues}-issue threshold is now unreachable. Outcomes continue to be recorded.`);
  }
  const modelPicker = $("#forecast-comparison-model");
  const canCompare = comparing && selectedPayload?.comparisonHasPrevious;
  if (previousToggle) {
    $("#forecast-previous-option").hidden = !canCompare;
    previousToggle.checked = Boolean(canCompare && state.showPrevious);
  }
  if (modelPicker) modelPicker.hidden = !(canCompare && (!previousToggle || showBoth));
  if (previousKey) {
    previousKey.hidden = !showBoth;
    text("#forecast-model-picker-label", showBoth ? "Model details" : "Show forecast");
    text("#forecast-predicted-label", showBoth ? windLabels.current : windLabels[selectedModel] || "Forecast");
    $("#forecast-predicted-label").parentElement.classList.toggle("wind-previous", !showBoth && selectedModel === "previous");
    text("#forecast-range-label", selectedModel ? `${windLabels[selectedModel]} range` : "Prediction range");
  }
  $$("[data-forecast-comparison-model]").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.dataset.forecastComparisonModel === selectedPayload?.comparisonSource)));
  const comparisonNote = $("#forecast-comparison-note");
  if (comparisonNote) {
    comparisonNote.hidden = !comparing;
    const matched = matchedObservationCount(selectedPayload, state.area, state.target);
    const count = `${matched} matched observed ${matched === 1 ? "hour" : "hours"}`;
    comparisonNote.textContent = showBoth
      ? `Both models use the same reference hour · ${count}. Select a model to highlight its line and see its statistics and range.`
      : selectedPayload?.comparisonSource === "previous"
      ? `Historical comparison from the previous wind model · ${count}.`
      : `${count}${matched < 2 ? ". Observations are shown as dots until a line can be drawn." : "."}`;
  }
  $("#forecast-empty").hidden = Boolean(record);
  text(
    "#forecast-empty",
    state.view === "comparison"
      ? "We’re saving forecasts now. Comparisons will appear as the next hourly observations arrive."
      : "A forecast will appear when electricity and weather data are available.",
  );
  const stats = forecastStats(record, state.area, state.target, selectedPayload?.pairedCutoff || record?.issuedAt);
  const live = selectedPayload?.performance?.[state.area]?.[state.target];
  const paired = state.target === "wind" ? payload?.windComparison?.[state.area] : null;
  const matched = $("#wind-matched-detail");
  if (matched) matched.hidden = !(comparing && paired);
  if (matched && !matched.hidden) {
    const detail = $("#wind-matched-scores");
    detail.replaceChildren();
    for (const [lead, row] of [["All leads", paired], ...paired.byLead.map((b) => [`${b.start}–${b.end} hours`, b])]) {
      const tr = document.createElement("tr");
      for (const value of [lead, power(row.previousMAE), power(row.currentMAE), String(row.hours)]) {
        const cell = document.createElement("td");
        cell.textContent = value;
        tr.append(cell);
      }
      detail.append(tr);
    }
    text("#wind-matched-count", `${paired.origins} matched outlooks cover ${paired.distinctHours} distinct observed hours. In the last seven days the previous model issued for ${paired.previousOrigins} reference hours and the current model for ${paired.currentOrigins}.`);
  }
  $("#forecast-stats").replaceChildren(
    ...(stats
      ? [
          stat(`${stats.hours}-hour average`, power(stats.average), names[state.target]),
          stat("Forecast peak", power(stats.peak), utc(stats.peakTime)),
          stat(
            paired ? "Matched wind error" : "Live mean error",
            paired ? (paired.hours ? power(selectedPayload?.comparisonSource === "previous" ? paired.previousMAE : paired.currentMAE) : "Collecting outcomes") :
            live?.forecastHours >= 24
              ? power(live.maeMW)
              : "Collecting outcomes",
            paired ? `Last 7 days · ${paired.hours} paired forecast-hours · ${paired.distinctHours} distinct observed hours` : live?.forecastHours
              ? `${live.forecastHours} forecasted hours · ${live.origins} issued outlooks · last 7 days`
              : "Measured after forecasts are issued",
          ),
        ]
      : []),
  );
  text(
    "#forecast-timing",
    record
      ? `${state.view === "comparison" ? `Comparing the forecast issued ${utc(record.issuedAt)}. ` : ""}Hourly average power · points mark hour ends · all times UTC. ${weatherTiming(record)}`
      : "Hourly average power · points mark hour ends · all times UTC.",
  );
  $("#forecast-download").disabled = !record;
  const hasRange = points.some(hasPredictionRange);
  $("#forecast-range-toggle").disabled = !hasRange;
  const action = $(".range-action");
  if (action) action.textContent = hasRange ? "Show prediction range" : "Prediction range unavailable";
  $("#forecast-range-toggle").checked = state.range && hasRange;
  $("#forecast-range-key").hidden = !(state.range && hasRange);
  $("#forecast-range-key").classList.toggle("wind-previous", selectedModel === "previous");
  const rangeTarget = $("#forecast-range-target");
  if (rangeTarget) {
    rangeTarget.hidden = !hasRange;
    if (hasRange) rangeTarget.textContent = live?.rangeHours >= 24
      ? `${Math.round(live.rangeCoverage * 100)}% recent coverage · 80% target` : "80% coverage target";
  }
  const audit = selectedPayload?.rangeValidation?.series?.[state.area]?.[state.target];
  let rangeNote =
    record?.rangeUnavailableReason || "This outlook has no saved prediction range. Ranges are never added to old forecasts.";
  if (record?.modelVersion === "fresh-wind-2026-11-18" && record.rangeUnavailableReason) {
    rangeNote = "The current wind model shows point forecasts only. Its prediction ranges did not meet the 80% coverage target consistently across forecast hours.";
  }
  const undercoverage = hasRange && rangeUndercoverage(live);
  if (hasRange) {
    rangeNote = `${undercoverage ? "Recent observations fall outside this range more often than intended. " : ""}Experimental, 80% target for each hour. ${state.target === "solar" ? "Daylight only; overnight ranges did not pass validation. " : ""}`;
    if (audit && record.ranges.version === selectedPayload.rangeValidation.version) {
      rangeNote += `Historical ${state.target === "solar" ? "daylight " : ""}coverage: ${Math.round(audit.coverage * 100)}% across ${audit.origins} forecast dates. `;
    }
    rangeNote +=
      live?.rangeHours >= 24
        ? `Live coverage: ${Math.round(live.rangeCoverage * 100)}% of ${live.rangeHours} forecasted hours from ${live.rangeOrigins} outlooks (last 7 days).`
        : "Live coverage: collecting outcomes.";
  }
  text("#forecast-range-note", rangeNote);
  $("#forecast-range-note").classList.toggle("undercoverage", undercoverage);
  $("#forecast-range-note").classList.toggle("uncalibrated", Boolean(record?.rangeUnavailableReason));
  renderExplanation(record);
  draw(record, points, selectedModel, showBoth);
}

function weatherTiming(record) {
  if (state.target !== "wind" || !record.weatherSources) {
    return `Weather run: ${utc(record.weatherRun)}.`;
  }
  const weight = record.dmiWeights[state.area];
  const runs = [];
  if (weight < 1 && record.weatherSources.ecmwf) runs.push(`ECMWF: ${utc(record.weatherSources.ecmwf.run)}`);
  if (weight > 0 && record.weatherSources.dmi) runs.push(`DMI: ${utc(record.weatherSources.dmi.run)}`);
  const recent = record.recentWind?.[state.area]?.observationEnd;
  return `${runs.join(" · ")}.${recent ? ` Wind readings through ${utc(recent)}.` : ""}`;
}

function renderExplanation(record) {
  const items = record?.explanations?.areas?.[state.area]?.load?.filter((item) => Date.parse(record.times[item.lead - 1]) > Date.parse(record.issuedAt));
  const visible = state.target === "load" && Boolean(items?.length);
  $("#forecast-explanation").hidden = !visible;
  if (!visible) return;
  const select = $("#forecast-explanation-hour");
  select.replaceChildren();
  for (const item of items) {
    const option = document.createElement("option");
    option.value = item.lead;
    option.textContent = utc(record.times[item.lead - 1]);
    select.append(option);
  }
  if (!items.some((item) => item.lead === state.explainLead)) {
    state.explainLead = items[0].lead;
  }
  select.value = String(state.explainLead);
  const item = items.find((item) => item.lead === state.explainLead);
  const ready = item.status === "ready";
  text(
    "#forecast-explanation-status",
    ready
      ? "Positive contributions raise this model’s prediction; negative contributions lower it."
      : "This hour’s explanation changes too much with the reference sample to display reliably.",
  );
  $("#forecast-explanation-values").replaceChildren();
  $("#forecast-explanation-bars").replaceChildren();
  $(".forecast-explanation-caption").hidden = !ready;
  if (!ready) return;
  $("#forecast-explanation-values").append(
    stat("Reference prediction", power(item.baselineMW), "Tree model"),
    stat("Explained prediction", power(item.predictionMW), "Tree model"),
    stat(
      "Published forecast",
      power(record.areas[state.area].load[item.lead - 1]),
      "Full ensemble",
    ),
  );
  const maxContribution = Math.max(
    ...item.contributions.map((contribution) => Math.abs(contribution.mw)),
    1,
  );
  for (const contribution of [...item.contributions].sort(
    (a, b) => Math.abs(b.mw) - Math.abs(a.mw),
  )) {
    const row = document.createElement("div");
    row.className = "forecast-contribution";
    const name = document.createElement("span");
    name.textContent = contribution.name;
    const track = document.createElement("span");
    track.className = "forecast-contribution-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("i");
    const width = (Math.abs(contribution.mw) / maxContribution) * 50;
    bar.style.width = `${width}%`;
    bar.style.left = `${contribution.mw < 0 ? 50 - width : 50}%`;
    bar.className = contribution.mw < 0 ? "negative" : "positive";
    track.append(bar);
    const value = document.createElement("strong");
    value.textContent = `${contribution.mw < 0 ? "−" : "+"}${power(Math.abs(contribution.mw))}`;
    row.append(name, track, value);
    $("#forecast-explanation-bars").append(row);
  }
}

function draw(record, points, selectedModel, showBoth) {
  const isPrice = state.target === "price";
  const format = isPrice ? euro : power;
  const interval = time => hourInterval(isPrice ? time + HOUR : time);
  const divisor = isPrice ? 1 : 1000;
  const svg = d3.select("#forecast-chart");
  svg.selectAll("*").remove();
  $("#forecast-tooltip").hidden = true;
  svg.on("pointermove pointerdown pointerleave keydown", null);
  const transition =
    !isPrice && record && state.view === "outlook"
      ? forecastTransition(points, record.origin)
      : null;
  const transitionKey = $("#forecast-transition-key");
  if (transitionKey) transitionKey.hidden = !transition;
  const width = $("#forecast-chart-wrap").clientWidth;
  const height = width < 600 ? 300 : 360;
  svg.attr("viewBox", `0 0 ${width} ${height}`);
  if (!record || !points.length) {
    activeIndex = 0;
    return;
  }
  activeIndex = 0;
  svg.append("title").text(`${names[state.target]} · ${state.area} · ${isPrice ? "EUR/MWh" : "hourly power in gigawatts"}`);
  let forecastDescription = "Dashed blue lines show predictions.";
  if (showBoth) {
    forecastDescription = "The dashed blue line shows the current wind model and the dotted orange line shows the previous wind model.";
  } else if (selectedModel === "previous") {
    forecastDescription = "The dotted orange line shows the previous wind forecast.";
  }
  svg
    .append("desc")
    .text(
      isPrice ? "Solid lines show published prices. Dashed lines indicate model estimates where available. Points mark hour starts. Use arrow keys to inspect hourly prices." :
      `Solid lines and dots show recorded readings. ${forecastDescription}${transition ? " The faint dotted line is a visual transition between consecutive observed and forecast hours." : ""}${state.range ? " Shading shows the selected forecast’s experimental 80%-target hourly prediction range, where available." : ""} Points mark hour ends. Use arrow keys to inspect each hourly average.`,
    );
  const margin = { top: 24, right: 24, bottom: 48, left: 58 };
  const x = d3
    .scaleUtc()
    .domain(d3.extent(points, (point) => new Date(point.time)))
    .range([margin.left, width - margin.right]);
  const maximum =
    d3.max(points, (point) =>
      Math.max(
        point.observed ?? 0,
        point.predicted ?? 0,
        point.alternate ?? 0,
        state.range ? Math.max(point.upper ?? 0, point.alternateUpper ?? 0) : 0,
      ),
    ) || 1;
  const minimum = isPrice ? d3.min(points, point =>
    Math.min(0, point.observed ?? 0, point.predicted ?? 0, state.range ? point.lower ?? 0 : 0)) : 0;
  const y = d3
    .scaleLinear()
    .domain([minimum * 1.08, (maximum / divisor) * 1.08])
    .nice()
    .range([height - margin.bottom, margin.top]);
  const axis = svg.append("g").attr("class", "forecast-axis");
  axis
    .append("g")
    .attr("transform", `translate(${margin.left},0)`)
    .call(
      d3
        .axisLeft(y)
        .ticks(4)
        .tickSize(-(width - margin.left - margin.right))
        .tickFormat((d) => `${d}`),
    );
  axis
    .append("g")
    .attr("transform", `translate(0,${height - margin.bottom})`)
    .call(
      d3
        .axisBottom(x)
        .ticks(width < 600 ? 4 : 8)
        .tickFormat(d3.utcFormat("%d %b %Hh")),
    );
  svg
    .append("text")
    .attr("x", margin.left)
    .attr("y", 15)
    .attr("class", "forecast-unit")
    .text(isPrice ? "EUR/MWh" : "GW");
  if (state.range && points.some(hasPredictionRange)) {
    const band = d3
      .area()
      .defined(hasPredictionRange)
      .x((point) => x(point.time))
      .y0((point) => y(point.lower / divisor))
      .y1((point) => y(point.upper / divisor));
    svg
      .append("path")
      .datum(points)
      .attr("d", band)
      .attr("class", "forecast-range-band")
      .classed("wind-previous", selectedModel === "previous");
  }
  const origin = Date.parse(record.origin);
  if (origin > points[0].time && origin < points.at(-1).time) {
    svg
      .append("line")
      .attr("x1", x(origin))
      .attr("x2", x(origin))
      .attr("y1", margin.top)
      .attr("y2", height - margin.bottom)
      .attr("class", "forecast-origin");
    svg
      .append("text")
      .attr("x", x(origin) + 8)
      .attr("y", margin.top + 13)
      .attr("class", "forecast-unit")
      .text("Outlook →");
  }
  const predictions = showBoth ? ["current", "previous"].map(model => ({
    key: model === selectedModel ? "predicted" : "alternate", label: windLabels[model], model,
  })) : [{key: "predicted", label: isPrice ? "Model estimate" : windLabels[selectedModel] || "Forecast", model: selectedModel}];
  const series = [{key: "observed", label: isPrice ? "Published" : "Observed"}, ...predictions];
  for (const {key, label, model} of series) {
    const modelClass = model ? ` wind-${model}` : "";
    const line = d3
      .line()
      .defined((point) => usable(point[key]))
      .x((point) => x(point.time))
      .y((point) => y(point[key] / divisor));
    svg
      .append("path")
      .datum(points)
      .attr("d", line)
      .attr("class", `forecast-line forecast-${key}${modelClass}`);
    svg.append("g").selectAll("circle")
      .data(isolatedPoints(points, key)).join("circle")
      .attr("cx", point => x(point.time)).attr("cy", point => y(point[key] / divisor))
      .attr("r", 4).attr("class", `forecast-point forecast-${key}-point${modelClass}`)
      .append("title").text(point => `${label}: ${format(point[key])} · ${interval(point.time)}`);
  }
  if (showBoth) svg.select(".forecast-line.forecast-predicted").raise();
  if (transition) {
    svg
      .append("path")
      .datum(transition)
      .attr("class", "forecast-transition")
      .attr(
        "d",
        d3
          .line()
          .x((point) => x(point.time))
          .y((point) => y(point.value / 1000)),
      )
      .append("title")
      .text(
        "Visual transition between consecutive observed and forecast hours",
      );
  }
  const cursor = svg
    .append("line")
    .attr("class", "forecast-cursor")
    .attr("y1", margin.top)
    .attr("y2", height - margin.bottom)
    .style("display", "none");
  function inspect(index) {
    activeIndex = Math.max(0, Math.min(points.length - 1, index));
    const point = points[activeIndex];
    cursor
      .attr("x1", x(point.time))
      .attr("x2", x(point.time))
      .style("display", null);
    const tooltip = $("#forecast-tooltip");
    tooltip.replaceChildren();
    const lines = [
      interval(point.time),
      ...series.filter(({key}) => !isPrice || usable(point[key])).map(({key, label}) => `${label}: ${format(point[key])}`),
    ];
    if (isPrice && lines.length === 1) lines.push("Price unavailable");
    if (showBoth && usable(point.predicted) && usable(point.alternate)) {
      const difference = selectedModel === "current" ? point.predicted - point.alternate : point.alternate - point.predicted;
      const amount = Math.abs(difference) < 1 ? "less than 1 MW" : `${Math.round(Math.abs(difference))} MW`;
      lines.push(difference === 0 ? "Both forecasts agree." : `Current model is ${amount} ${difference > 0 ? "higher" : "lower"}.`);
    }
    if (state.range && hasPredictionRange(point)) {
      const rangeLabel = selectedModel ? `${windLabels[selectedModel]} range` : "80% target range";
      lines.push(
        `${rangeLabel}: ${format(point.lower)} – ${format(point.upper)}`,
      );
    }
    if (transition?.some((endpoint) => endpoint.time === point.time)) {
      lines.push("Dotted link: visual transition only.");
    }
    for (const content of lines) {
      const row = document.createElement("div");
      row.textContent = content;
      tooltip.append(row);
    }
    tooltip.hidden = false;
    tooltip.style.left = `${Math.max(8, Math.min(width - tooltip.offsetWidth - 8, x(point.time) + 12))}px`;
  }
  svg.on("pointermove pointerdown", (event) => {
    const [px] = d3.pointer(event);
    const stamp = +x.invert(px);
    inspect(d3.bisector((point) => point.time).center(points, stamp));
  });
  svg.on("pointerleave", (event) => {
    if (event.pointerType === "touch") return;
    cursor.style("display", "none");
    $("#forecast-tooltip").hidden = true;
  });
  svg.on("keydown", (event) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      inspect(activeIndex + (event.key === "ArrowRight" ? 1 : -1));
    }
    if (event.key === "Escape") {
      $("#forecast-tooltip").hidden = true;
      cursor.style("display", "none");
    }
  });
}
previousToggle?.addEventListener("change", () => {
  state.showPrevious = previousToggle.checked;
  state.comparisonModel = "current";
  render();
});
$("#forecast-range-toggle").addEventListener("change", (event) => {
  state.range = event.target.checked;
  try {
    localStorage.setItem(
      "open-current-prediction-range",
      state.range ? "on" : "off",
    );
  } catch {}
  render();
});
$("#forecast-explanation-hour").addEventListener("change", (event) => {
  state.explainLead = Number(event.target.value);
  render();
});

for (const key of ["area", "target", "view"]) {
  $$(`[data-forecast-${key}]`).forEach((button) =>
    button.addEventListener("click", () => {
      const next = button.dataset[`forecast${key[0].toUpperCase() + key.slice(1)}`];
      if (key === "target" && (state.target === "price") !== (next === "price")) {
        state.view = "outlook";
      }
      state[key] = next;
      render();
    }),
  );
}
$$("[data-forecast-comparison-model]").forEach((button) =>
  button.addEventListener("click", () => {
    state.comparisonModel = button.dataset.forecastComparisonModel;
    render();
  }));
$("#forecast-download").onclick = () => {
  if (state.target === "price") {
    const { available, issuedAt } = priceSeries(payload?.prices, state.area, state.view === "comparison");
    if (available.length) download({ area: state.area, unit: "EUR/MWh", issuedAt,
      hours: available.map(({ time, observed, ...other }) => ({ start: new Date(time).toISOString(), published: observed, ...other })) },
      `open-current-prices-${state.area}.json`);
    return;
  }
  const selected = viewPayload(payload, state.area, state.target, state.view, comparisonPreference());
  const record = state.view === "comparison" ? selected?.comparison : selected?.latest;
  if (record) download(record, `open-current-forecast-${record.origin.slice(0, 10)}.json`);
};

function download(record, filename) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(record, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function refreshMarkets() {
  const section = $("#markets-message");
  if (!section) return;
  import("./markets.js?v=400fc9a5d640").then(({updateMarkets}) => updateMarkets(payload?.markets)).catch(() => {
    section.textContent = "The price outlook is temporarily unavailable.";
    section.hidden = false;
    $("#markets-content").hidden = true;
  });
}

async function refresh() {
  if (document.hidden) return;
  try {
    const response = await fetch("data/forecasts.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(response.status);
    const next = await response.json();
    if (next.schema !== 1) throw new Error("schema");
    if (Date.parse(next.checkedAt) < Date.parse(payload?.checkedAt)) {
      render();
      return;
    }
    payload = next;
    render();
  } catch {
    if (payload) {
      render();
    } else {
      text(
        "#forecast-status",
        "Forecasts are temporarily unavailable. Please try again shortly.",
      );
      $("#forecast-status").dataset.status = "unavailable";
    }
  } finally {
    refreshMarkets();
  }
}
let resizeTimer;
new ResizeObserver(() => {
  clearTimeout(resizeTimer);
  // A new viewBox changes the height. Redrawing for that event clears keyboard inspection.
  const width = $("#forecast-chart-wrap").clientWidth;
  if (width && $("#forecast-chart").viewBox.baseVal.width !== width) {
    resizeTimer = setTimeout(render, 80);
  }
}).observe($("#forecast-chart-wrap"));
refresh();
setInterval(refresh, 5 * 60 * 1000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
