const apiBase = window.location.protocol === "file:" ? "http://127.0.0.1:5000" : "";

const state = {
  result: null
};

const elements = {
  forecastSection: document.getElementById("forecastSection"),
  analyticsSection: document.getElementById("analyticsSection"),
  forecastNavButton: document.getElementById("forecastNavButton"),
  analyticsNavButton: document.getElementById("analyticsNavButton"),
  ticker: document.getElementById("ticker"),
  customTicker: document.getElementById("customTicker"),
  priceColumn: document.getElementById("priceColumn"),
  period: document.getElementById("period"),
  method: document.getElementById("method"),
  horizon: document.getElementById("horizon"),
  optionType: document.getElementById("optionType"),
  strikePrice: document.getElementById("strikePrice"),
  expiryDays: document.getElementById("expiryDays"),
  riskFreeRate: document.getElementById("riskFreeRate"),
  marketOptionPrice: document.getElementById("marketOptionPrice"),
  priceOptionButton: document.getElementById("priceOptionButton"),
  runButton: document.getElementById("runButton"),
  downloadButton: document.getElementById("downloadButton"),
  rowCount: document.getElementById("rowCount"),
  decision: document.getElementById("decision"),
  model: document.getElementById("model"),
  rmse: document.getElementById("rmse"),
  mape: document.getElementById("mape"),
  chartTitle: document.getElementById("chartTitle"),
  forecastChart: document.getElementById("forecastChart"),
  forecastRows: document.getElementById("forecastRows"),
  evaluationRows: document.getElementById("evaluationRows"),
  svm: document.getElementById("svm"),
  mlp: document.getElementById("mlp"),
  mlr: document.getElementById("mlr"),
  regime: document.getElementById("regime"),
  optionView: document.getElementById("optionView"),
  optionRows: document.getElementById("optionRows"),
  refreshAnalyticsButton: document.getElementById("refreshAnalyticsButton"),
  analyticsTotalRuns: document.getElementById("analyticsTotalRuns"),
  analyticsForecasts: document.getElementById("analyticsForecasts"),
  analyticsOptions: document.getElementById("analyticsOptions"),
  analyticsTickers: document.getElementById("analyticsTickers"),
  topTickerRows: document.getElementById("topTickerRows"),
  decisionRows: document.getElementById("decisionRows"),
  recentAnalysisRows: document.getElementById("recentAnalysisRows"),
  lastRunLabel: document.getElementById("lastRunLabel"),
  toast: document.getElementById("toast")
};

elements.forecastNavButton.addEventListener("click", () => scrollToSection(elements.forecastSection));
elements.analyticsNavButton.addEventListener("click", () => {
  loadAnalytics();
  scrollToSection(elements.analyticsSection);
});
elements.runButton.addEventListener("click", getForecast);
elements.priceOptionButton.addEventListener("click", priceOption);
elements.downloadButton.addEventListener("click", downloadForecast);
elements.refreshAnalyticsButton.addEventListener("click", loadAnalytics);
elements.ticker.addEventListener("change", () => {
  elements.customTicker.value = "";
  getForecast();
});

getForecast();
loadAnalytics();

function selectedTicker() {
  const custom = elements.customTicker.value.trim();
  return custom || elements.ticker.value;
}

async function getForecast() {
  const ticker = selectedTicker();
  if (!ticker) {
    showToast("Enter a ticker.", true);
    return;
  }

  elements.runButton.disabled = true;
  elements.runButton.innerHTML = "Running...";

  const params = new URLSearchParams({
    price: elements.priceColumn.value,
    period: elements.period.value,
    method: elements.method.value,
    horizon: elements.horizon.value
  });

  try {
    const response = await fetch(`${apiBase}/api/forecast/${encodeURIComponent(ticker)}?${params}`);
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Forecast failed.");
    }
    state.result = data;
    renderDashboard(data);
    loadAnalytics();
    showToast("Forecast updated.");
  } catch (error) {
    showToast(error.message || "Server not responding.", true);
  } finally {
    elements.runButton.disabled = false;
    elements.runButton.innerHTML = '<span aria-hidden="true">&gt;</span> Run forecast';
  }
}

function renderDashboard(data) {
  elements.rowCount.textContent = `${data.diagnostics.rowCount} rows`;
  elements.decision.textContent = data.decision;
  elements.decision.className = decisionClass(data.decision);
  elements.model.textContent = data.methodLabel;
  elements.rmse.textContent = formatNumber(data.metrics.rmse);
  elements.mape.textContent = data.metrics.mape === null ? "--" : `${formatNumber(data.metrics.mape)}%`;
  elements.chartTitle.textContent = `${data.ticker} ${data.priceColumn} forecast`;

  elements.svm.textContent = data.signal.svm;
  elements.mlp.textContent = data.signal.mlp;
  elements.mlr.textContent = data.signal.mlr;
  elements.regime.textContent = data.signal.regime;

  if (!elements.strikePrice.value && data.latestPrice) {
    elements.strikePrice.value = Number(data.latestPrice).toFixed(2);
  }

  elements.forecastRows.innerHTML = data.forecast.map(row => `
    <tr>
      <td>${escapeHtml(row.date)}</td>
      <td>${formatNumber(row.forecast)}</td>
      <td>${formatNumber(row.lower)}</td>
      <td>${formatNumber(row.upper)}</td>
    </tr>
  `).join("");

  elements.evaluationRows.innerHTML = data.evaluations.map(row => `
    <tr>
      <td>${escapeHtml(row.methodLabel)}</td>
      <td>${formatNumber(row.metrics.rmse)}</td>
      <td>${formatNumber(row.metrics.mae)}</td>
      <td>${row.metrics.mape === null ? "--" : `${formatNumber(row.metrics.mape)}%`}</td>
    </tr>
  `).join("");

  renderChart(data.history, data.forecast);
}

async function priceOption() {
  const ticker = selectedTicker();
  if (!ticker) {
    showToast("Enter a ticker.", true);
    return;
  }

  elements.priceOptionButton.disabled = true;
  elements.priceOptionButton.textContent = "Pricing...";

  const params = new URLSearchParams({
    price: elements.priceColumn.value,
    period: elements.period.value,
    optionType: elements.optionType.value,
    strike: elements.strikePrice.value,
    days: elements.expiryDays.value,
    riskFreeRate: elements.riskFreeRate.value,
    marketPrice: elements.marketOptionPrice.value
  });

  try {
    const response = await fetch(`${apiBase}/api/option-price/${encodeURIComponent(ticker)}?${params}`);
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Option pricing failed.");
    }
    renderOptionPrice(data);
    loadAnalytics();
    showToast("Option price updated.");
  } catch (error) {
    showToast(error.message || "Option pricing failed.", true);
  } finally {
    elements.priceOptionButton.disabled = false;
    elements.priceOptionButton.textContent = "Price option";
  }
}

function renderOptionPrice(data) {
  elements.optionView.textContent = data.view;
  elements.optionView.className = `option-view ${optionViewClass(data.view)}`;

  elements.optionRows.innerHTML = `
    <tr>
      <td>${escapeHtml(data.ticker)}</td>
      <td>${escapeHtml(data.optionType)}</td>
      <td>${formatNumber(data.spot)}</td>
      <td>${formatNumber(data.strike)}</td>
      <td>${data.expirationDate ? escapeHtml(data.expirationDate) : "--"}</td>
      <td>${formatNumber(data.daysToExpiry)}</td>
      <td>${formatNumber(data.volatility)}%</td>
      <td>${formatNumber(data.blackScholesValue)}</td>
      <td>${formatNumber(data.realOptionPrice)}</td>
      <td>${data.realOptionSource ? escapeHtml(data.realOptionSource) : "--"}</td>
      <td>${formatNumber(data.difference)}</td>
      <td>${data.differencePercent === null ? "--" : `${formatNumber(data.differencePercent)}%`}</td>
    </tr>
  `;

  if (data.realOptionError) {
    showToast(data.realOptionError, true);
  }
}

async function loadAnalytics() {
  try {
    const response = await fetch(`${apiBase}/api/analytics`);
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Analytics failed.");
    }
    renderAnalytics(data);
  } catch (error) {
    console.warn("Analytics unavailable:", error.message || error);
  }
}

function renderAnalytics(data) {
  const summary = data.summary || {};
  elements.analyticsTotalRuns.textContent = formatNumber(summary.totalRuns || 0);
  elements.analyticsForecasts.textContent = formatNumber(summary.forecasts || 0);
  elements.analyticsOptions.textContent = formatNumber(summary.optionPrices || 0);
  elements.analyticsTickers.textContent = formatNumber(summary.uniqueTickers || 0);
  elements.lastRunLabel.textContent = summary.lastRun ? `Last run ${formatDateTime(summary.lastRun)}` : "No runs yet";

  elements.topTickerRows.innerHTML = (data.topTickers || []).length
    ? data.topTickers.map(row => `
      <tr>
        <td>${escapeHtml(row.ticker)}</td>
        <td>${formatNumber(row.runs)}</td>
      </tr>
    `).join("")
    : '<tr><td colspan="2">No activity yet.</td></tr>';

  elements.decisionRows.innerHTML = (data.decisions || []).length
    ? data.decisions.map(row => `
      <tr>
        <td>${escapeHtml(row.decision)}</td>
        <td>${formatNumber(row.runs)}</td>
      </tr>
    `).join("")
    : '<tr><td colspan="2">No signals yet.</td></tr>';

  elements.recentAnalysisRows.innerHTML = (data.recent || []).length
    ? data.recent.map(row => `
      <tr>
        <td>${formatDateTime(row.created_at)}</td>
        <td>${eventLabel(row.event_type)}</td>
        <td>${escapeHtml(row.ticker || "--")}</td>
        <td>${escapeHtml(row.decision || "--")}</td>
        <td>${escapeHtml(row.method || row.option_type || "--")}</td>
        <td>${formatNumber(row.metric_rmse)}</td>
        <td>${formatNumber(row.black_scholes_value)}</td>
        <td>${formatNumber(row.real_option_price)}</td>
        <td>${row.difference_percent === null ? "--" : `${formatNumber(row.difference_percent)}%`}</td>
      </tr>
    `).join("")
    : '<tr><td colspan="9">Run a forecast or option price to start collecting analysis.</td></tr>';
}

function eventLabel(value) {
  if (value === "option_price") return "Option";
  if (value === "forecast") return "Forecast";
  return value || "--";
}

function renderChart(history, forecast) {
  const svg = elements.forecastChart;
  const width = 960;
  const height = 420;
  const margin = { top: 30, right: 36, bottom: 48, left: 64 };
  const chartWidth = width - margin.left - margin.right;
  const chartHeight = height - margin.top - margin.bottom;
  const all = [
    ...history.map(point => ({ value: point.value })),
    ...forecast.flatMap(point => [{ value: point.forecast }, { value: point.lower }, { value: point.upper }])
  ].filter(point => Number.isFinite(point.value));

  if (!history.length || !forecast.length || !all.length) {
    svg.innerHTML = "";
    return;
  }

  const min = Math.min(...all.map(point => point.value));
  const max = Math.max(...all.map(point => point.value));
  const padding = Math.max((max - min) * 0.12, 1);
  const yMin = Math.max(0, min - padding);
  const yMax = max + padding;
  const totalPoints = history.length + forecast.length;
  const xMax = Math.max(totalPoints - 1, 1);

  const x = index => margin.left + (index / xMax) * chartWidth;
  const y = value => margin.top + chartHeight - ((value - yMin) / (yMax - yMin || 1)) * chartHeight;

  const historyPath = pathFor(history.map((point, index) => [x(index), y(point.value)]));
  const startIndex = history.length - 1;
  const forecastPath = pathFor([
    [x(startIndex), y(history[history.length - 1].value)],
    ...forecast.map((point, index) => [x(startIndex + index + 1), y(point.forecast)])
  ]);

  const upper = forecast.map((point, index) => [x(startIndex + index + 1), y(point.upper)]);
  const lower = forecast.map((point, index) => [x(startIndex + index + 1), y(point.lower)]).reverse();
  const band = upper.length
    ? `M ${upper[0][0]} ${upper[0][1]} ${upper.slice(1).map(point => `L ${point[0]} ${point[1]}`).join(" ")} ${lower.map(point => `L ${point[0]} ${point[1]}`).join(" ")} Z`
    : "";

  const grid = [0, 0.25, 0.5, 0.75, 1].map(position => {
    const yy = margin.top + chartHeight * position;
    const label = yMax - (yMax - yMin) * position;
    return `
      <line class="grid-line" x1="${margin.left}" y1="${yy}" x2="${width - margin.right}" y2="${yy}"></line>
      <text class="chart-label" x="${margin.left - 12}" y="${yy + 4}" text-anchor="end">${formatNumber(label)}</text>
    `;
  }).join("");

  const markerStep = Math.max(1, Math.ceil(history.length / 12));
  const historyDots = history
    .map((point, index) => index % markerStep === 0 || index === history.length - 1
      ? `<circle class="history-dot" cx="${x(index)}" cy="${y(point.value)}" r="4"></circle>`
      : "")
    .join("");

  const forecastDots = forecast.map((point, index) =>
    `<circle class="forecast-dot" cx="${x(startIndex + index + 1)}" cy="${y(point.forecast)}" r="4"></circle>`
  ).join("");

  svg.innerHTML = `
    ${grid}
    <line class="axis-line" x1="${margin.left}" y1="${height - margin.bottom}" x2="${width - margin.right}" y2="${height - margin.bottom}"></line>
    <line class="axis-line" x1="${margin.left}" y1="${margin.top}" x2="${margin.left}" y2="${height - margin.bottom}"></line>
    <path class="confidence-band" d="${band}"></path>
    <path class="history-line" d="${historyPath}"></path>
    <path class="forecast-line" d="${forecastPath}"></path>
    ${historyDots}
    ${forecastDots}
    <text class="chart-label" x="${x(0)}" y="${height - 18}" text-anchor="middle">${escapeHtml(history[0].date)}</text>
    <text class="chart-label" x="${x(startIndex)}" y="${height - 18}" text-anchor="middle">${escapeHtml(history[history.length - 1].date)}</text>
    <text class="chart-label" x="${x(totalPoints - 1)}" y="${height - 18}" text-anchor="middle">${escapeHtml(forecast[forecast.length - 1].date)}</text>
    <text class="chart-label legend" x="${width - margin.right}" y="${margin.top + 16}" text-anchor="end">History</text>
    <text class="chart-label legend forecast" x="${width - margin.right}" y="${margin.top + 36}" text-anchor="end">Forecast</text>
  `;
}

function pathFor(points) {
  return points.map((point, index) => `${index === 0 ? "M" : "L"} ${point[0]} ${point[1]}`).join(" ");
}

function downloadForecast() {
  if (!state.result) {
    showToast("No forecast is ready.", true);
    return;
  }

  const lines = [
    "date,forecast,lower,upper",
    ...state.result.forecast.map(row => [row.date, row.forecast, row.lower, row.upper].join(","))
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${state.result.ticker}-forecast.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

function decisionClass(value) {
  if (value === "BUY") return "buy";
  if (value === "SELL") return "sell";
  return "hold";
}

function optionViewClass(value) {
  if (value === "Market price is lower") return "undervalued";
  if (value === "Market price is higher") return "overvalued";
  if (value === "Near fair value") return "fair";
  if (value === "Real price unavailable") return "unavailable";
  return "";
}

function formatDateTime(value) {
  if (!value) return "--";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
}

function formatNumber(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function scrollToSection(section) {
  if (!section) return;
  section.scrollIntoView({ behavior: "smooth", block: "start" });
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function showToast(message, isError = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("error", isError);
  elements.toast.classList.add("show");
  window.clearTimeout(showToast.timeout);
  showToast.timeout = window.setTimeout(() => {
    elements.toast.classList.remove("show");
  }, 2600);
}
