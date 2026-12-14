const $ = (selector) => document.querySelector(selector);
let activeReport;
let loading = false;
let briefingController;
const day = (value, options = {day: 'numeric', month: 'short'}) => new Date(`${value}T12:00:00Z`).toLocaleDateString('en-GB', {...options, timeZone: 'UTC'});
const number = (value, digits = 1) => Number(value).toLocaleString('en-GB', {maximumFractionDigits: digits, minimumFractionDigits: digits});
const signed = (value) => `${value > 0 ? '+' : ''}${number(value)}`;
const csrf = () => document.cookie.split('; ').find((part) => part.startsWith('csrftoken='))?.split('=')[1];

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options, headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf(), ...options.headers},
    signal: AbortSignal.timeout(180000),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}). Please try again.`);
  return data;
}

function status(message, error = false) {
  $('#status').textContent = message;
  $('#status').classList.toggle('error', error);
  $('#status').hidden = !message;
}

function busy(value) {
  loading = value;
  $('#search-button').disabled = value;
  document.querySelectorAll('[data-place]').forEach(button => button.disabled = value);
  periodControls();
}

function periodControls() {
  const kind = $('#period-kind').value;
  $('#period-kind').disabled = loading;
  $('#period-month').hidden = kind !== 'month';
  $('#period-month').disabled = loading || kind !== 'month';
  $('#period-week').hidden = kind !== 'week';
  $('#period-week').disabled = loading || kind !== 'week';
  $('#apply-period').disabled = loading || !activeReport;
}

function selectedPeriod() {
  const kind = $('#period-kind').value;
  return {kind, value: kind === 'latest' ? '' : $(`#period-${kind}`).value};
}

async function loadReport(location, id) {
  if (loading) return;
  briefingController?.abort();
  busy(true);
  $('#search-results').hidden = true;
  status(`Gathering ${location?.name || 'your location'}'s weather, comparing ten years, and drawing charts…`);
  try {
    const data = id ? await api(`/api/reports/${id}`) : await api('/api/report', {
      method: 'POST', body: JSON.stringify({...(location ? {location} : {}), period:selectedPeriod()}),
    });
    render(data);
    history.replaceState({}, '', `/?report=${data.id}`);
    status('');
  } catch (error) {
    status(error.message, true);
  } finally {
    busy(false);
  }
}

function render(data) {
  activeReport = data;
  const s = data.summary;
  const selection = s.period_selection || {kind:'latest',value:''};
  $('#period-kind').value = selection.kind;
  if (selection.kind !== 'latest') $(`#period-${selection.kind}`).value = selection.value;
  $('#chart-period').textContent = selection.kind === 'week' ? 'YOUR SELECTED WEEK' : selection.kind === 'month' ? 'YOUR SELECTED MONTH' : '30-DAY OVERVIEW';
  $('#report').hidden = false;
  $('#period-label').textContent = `${day(s.period_start)} — ${day(s.period_end, {day:'numeric',month:'short',year:'numeric'})} · HISTORICAL REPORT`;
  $('#location-name').textContent = data.location.name;
  const country = document.createElement('span'); country.textContent = data.location.country; $('#location-name').append(country);
  $('#comparison-label').textContent = `Compared with the same dates in ${s.baseline_start_year}–${s.baseline_end_year}`;
  $('#temperature').textContent = `${number(s.mean_temperature)}°C`;
  $('#temperature-note').textContent = `Historical average ${number(s.baseline_temperature)}°C`;
  $('#anomaly').textContent = `${signed(s.temperature_anomaly)}°C`;
  $('#anomaly').className = `metric-value ${s.temperature_anomaly >= 0 ? 'warm' : 'cool'}`;
  $('#anomaly-note').textContent = `${s.temperature_percentile}th percentile of matched periods`;
  $('#rainfall').textContent = `${number(s.rainfall)} mm`;
  $('#rainfall-note').textContent = s.rainfall_percent === null ? 'Historical comparison unavailable' : `${Math.round(s.rainfall_percent)}% of the historical average`;
  $('#best-day').textContent = s.best_day ? day(s.best_day.date, {weekday:'short',day:'numeric'}) : '—';
  $('#best-note').textContent = s.best_day ? `${number(s.best_day.high)}° high · ${number(s.best_day.rain)} mm forecast` : 'Forecast unavailable';
  for (const kind of ['temperature', 'rainfall', 'history']) $(`#${kind}-chart`).src = data.files[`${kind}.png`];
  $('#download').href = data.files['daily.csv'];
  $('#source-download').href = data.files['sources.json'];
  $('#analysis-download').href = data.files['analysis.json'];
  $('#save').textContent = data.saved ? '✓ Saved to this browser' : '＋ Save report';
  $('#save').disabled = data.saved;
  $('#briefing-text').textContent = '';
  $('#briefing-text').hidden = true;
  $('#briefing-intro').hidden = false;
  $('#briefing-meta').textContent = '';
  $('#explain').disabled = false;
  $('#explain').textContent = 'Explain this weather ↗';
  $('#forecast').replaceChildren();
  const today = new Intl.DateTimeFormat('en-CA', {timeZone:data.location.timezone,year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  if (s.forecast.length) $('#forecast-dates').textContent = `Forecast · ${day(s.forecast[0].date)} – ${day(s.forecast.at(-1).date, {day:'numeric',month:'short',year:'numeric'})}`;
  s.forecast.forEach((forecast, index) => {
    const card = document.createElement('article');
    const best = forecast.date === s.best_day?.date;
    card.className = `forecast-day${best ? ' best' : ''}`;
    for (const [className, text] of [
      ['day-name', forecast.date === today ? 'Today' : day(forecast.date, {weekday:'long'})],
      ['day-date', day(forecast.date)],
      ['weather-icon', forecast.weather_code === 0 ? '☀' : forecast.weather_code >= 95 ? 'ϟ' : [71,73,75,77,85,86].includes(forecast.weather_code) ? '❄' : forecast.weather_code >= 51 ? '☂' : '☁'],
    ]) {const node = document.createElement('div'); node.className = className; node.textContent = text; card.append(node);}
    const temperatures = document.createElement('div'); temperatures.className = 'day-temperatures'; temperatures.textContent = `${Math.round(forecast.high)}°`;
    const low = document.createElement('span'); low.textContent = `${Math.round(forecast.low)}°`; temperatures.append(low); card.append(temperatures);
    const rain = document.createElement('div'); rain.className = 'day-rain'; rain.textContent = `${number(forecast.rain)} mm rain`; card.append(rain);
    const label = document.createElement('div'); label.className = 'best-label'; label.textContent = best ? 'Outdoor pick' : ''; card.append(label);
    $('#forecast').append(card);
  });
  $('#method-period').textContent = `This report covers ${day(s.period_start, {day:'numeric',month:'long',year:'numeric'})} to ${day(s.period_end, {day:'numeric',month:'long',year:'numeric'})}. It compares ${s.days} complete days with the same calendar dates in ${s.baseline_years} preceding years. ${s.source_rows.toLocaleString()} daily source records were retrieved.`;
  $('#method-stats').textContent = s.method;
  $('#method-confidence').textContent = `The historical mean temperature is ${number(s.baseline_temperature,2)}°C. Its 95% bootstrap confidence interval is ${number(s.baseline_mean_ci95[0],2)}°C to ${number(s.baseline_mean_ci95[1],2)}°C. This is uncertainty in the historical average, not a range for future weather.`;
  $('#method-trend').textContent = `A straight-line fit through the ten historical period means gives ${signed(s.period_trend_per_decade)}°C per decade over this sample (p = ${s.trend_p_value}). This short, season-specific estimate should not be read as a long-term climate trend.`;
  $('#report-footnote').textContent = `Report created ${new Date(data.created_at).toLocaleString('en-GB')} · Original analysis ${s.processing_seconds}s · Data and charts preserved with this report.`;
}

async function findPlaces(query, useFirst = false) {
  status(`Finding ${query}…`);
  try {
    const {results} = await api(`/api/search?q=${encodeURIComponent(query)}`);
    if (!results.length) {status('No matching cities. Try a nearby city or a different spelling.', true); return;}
    if (useFirst) {await loadReport(results[0]); return;}
    $('#search-results').replaceChildren();
    results.forEach(location => {
      const button = document.createElement('button'); button.type = 'button';
      button.textContent = [location.name, location.admin1, location.country].filter(Boolean).join(', ');
      button.addEventListener('click', () => {$('#city').value = location.name; loadReport(location);});
      $('#search-results').append(button);
    });
    $('#search-results').hidden = false;
    status('');
  } catch (error) {status(error.message, true);}
}

$('#search-form').addEventListener('submit', event => {event.preventDefault(); if (!loading) findPlaces($('#city').value.trim());});
document.querySelectorAll('[data-place]').forEach(button => button.addEventListener('click', () => findPlaces(button.dataset.place, true)));
document.addEventListener('click', event => {if (!event.target.closest('#search-form')) $('#search-results').hidden = true;});
$('#save').addEventListener('click', async () => {
  const report = activeReport;
  $('#save').disabled = true;
  try {await api(`/api/reports/${report.id}/save`, {method:'POST',body:'{}'}); if (activeReport.id === report.id) $('#save').textContent = '✓ Saved to this browser';}
  catch (error) {status(error.message, true); $('#save').disabled = false;}
});
$('#explain').addEventListener('click', async () => {
  const report = activeReport;
  const controller = new AbortController();
  briefingController = controller;
  const timeout = setTimeout(() => controller.abort(), 180000);
  $('#explain').disabled = true; $('#explain').textContent = 'Writing your briefing…';
  $('#briefing-text').textContent = ''; $('#briefing-text').hidden = false; $('#briefing-intro').hidden = true;
  $('#briefing-meta').textContent = 'Connecting to AI Gateway…';
  try {
    const response = await fetch(`/api/reports/${report.id}/explain`, {
      method:'POST', body:'{}', signal:controller.signal,
      headers:{'Content-Type':'application/json', 'Accept':'text/event-stream', 'X-CSRFToken':csrf()},
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.error || `Request failed (${response.status}). Please try again.`);
    }
    if (!response.headers.get('Content-Type')?.includes('text/event-stream')) throw new Error('A streaming response was not available. Please reload and try again.');
    await consumeBriefingEvents(response.body, (event, data) => {
      if (activeReport.id !== report.id) return;
      if (event === 'status') $('#briefing-meta').textContent = data.message;
      if (event === 'meta') $('#briefing-meta').textContent = `${data.model} via Neon AI Gateway · ${data.cached ? 'Saved briefing' : 'Generating…'}`;
      if (event === 'delta') $('#briefing-text').textContent += data.text;
      if (event === 'done') $('#briefing-meta').textContent = `${data.model} via Neon AI Gateway · ${data.cached ? 'Saved briefing' : 'Based on this saved report'}`;
    });
    if (activeReport.id !== report.id) return;
    $('#explain').textContent = '✓ Briefing ready';
  } catch (error) {if (activeReport.id === report.id) {$('#briefing-meta').textContent = error.name === 'AbortError' ? 'Briefing stopped. You can try again.' : error.message; $('#explain').disabled = false; $('#explain').textContent = 'Try again ↗';}}
  finally {clearTimeout(timeout); if (briefingController === controller) briefingController = null;}
});
$('#show-saved').addEventListener('click', async () => {
  $('#saved-panel').hidden = false; $('#saved-list').textContent = 'Loading…';
  try {
    const {reports} = await api('/api/saved'); $('#saved-list').replaceChildren();
    if (!reports.length) $('#saved-list').textContent = 'No saved reports yet. Save one below to return to it later.';
    reports.forEach(report => {
      const button = document.createElement('button'); button.className = 'saved-item'; button.textContent = `${report.location.name}, ${report.location.country}`;
      const date = document.createElement('span'); date.textContent = report.period_start ? `${day(report.period_start)} – ${day(report.period_end,{day:'numeric',month:'short',year:'numeric'})}` : new Date(report.created_at).toLocaleDateString('en-GB',{day:'numeric',month:'long',year:'numeric'}); button.append(date);
      button.addEventListener('click', () => {$('#saved-panel').hidden = true; loadReport(null,report.id);}); $('#saved-list').append(button);
    });
  } catch (error) {$('#saved-list').textContent = error.message;}
});
$('#close-saved').addEventListener('click', () => $('#saved-panel').hidden = true);
$('#period-kind').addEventListener('change', periodControls);
$('#period-form').addEventListener('submit', event => {
  event.preventDefault();
  if (!loading && activeReport) loadReport(activeReport.location);
});
document.addEventListener('keydown', event => {if(event.key === 'Escape') {$('#saved-panel').hidden = true; $('#search-results').hidden = true;}});
const initial = new URLSearchParams(location.search).get('report');
loadReport({name:'London', country:'United Kingdom', latitude:51.50853, longitude:-.12574, timezone:'Europe/London'}, initial);
