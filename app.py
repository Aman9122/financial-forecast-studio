from pathlib import Path
import csv
import io
import json
import math
import os
import sqlite3
from datetime import datetime, timezone, timedelta

from flask import Flask, Response, jsonify, request, send_from_directory
from flask_cors import CORS
import numpy as np
import pandas as pd
import yfinance as yf

from sklearn.svm import SVC
from sklearn.neural_network import MLPClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

try:
    from hmmlearn.hmm import GaussianHMM
except Exception:
    GaussianHMM = None


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "analysis_events.sqlite3"

app = Flask(__name__)
CORS(app)


METHOD_LABELS = {
    "auto": "Auto select",
    "exponential_smoothing": "Exponential smoothing",
    "moving_average": "Moving average",
    "linear_trend": "Linear trend",
}


OPTION_TYPES = {"call", "put"}


def init_db():
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS analysis_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                event_type TEXT NOT NULL,
                ticker TEXT,
                decision TEXT,
                method TEXT,
                metric_rmse REAL,
                metric_mape REAL,
                option_type TEXT,
                black_scholes_value REAL,
                real_option_price REAL,
                difference REAL,
                difference_percent REAL,
                details TEXT
            )
            """
        )


def log_event(event_type, ticker=None, **fields):
    init_db()
    details = fields.pop("details", {})
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            """
            INSERT INTO analysis_events (
                created_at, event_type, ticker, decision, method, metric_rmse,
                metric_mape, option_type, black_scholes_value, real_option_price,
                difference, difference_percent, details
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                event_type,
                ticker,
                fields.get("decision"),
                fields.get("method"),
                fields.get("metric_rmse"),
                fields.get("metric_mape"),
                fields.get("option_type"),
                fields.get("black_scholes_value"),
                fields.get("real_option_price"),
                fields.get("difference"),
                fields.get("difference_percent"),
                json.dumps(details),
            ),
        )


def query_all(query, params=()):
    init_db()
    with sqlite3.connect(DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(query, params).fetchall()]


def query_one(query, params=()):
    rows = query_all(query, params)
    return rows[0] if rows else {}


@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/<path:filename>")
def static_files(filename):
    if filename in {"style.css", "script.js"}:
        return send_from_directory(BASE_DIR, filename)
    return jsonify({"error": "Not found"}), 404


def as_float(value):
    if hasattr(value, "item"):
        value = value.item()
    if pd.isna(value):
        return None
    return round(float(value), 4)


def standard_normal_cdf(value):
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def historical_volatility(data, price_column="Close"):
    prices = pd.to_numeric(data[price_column], errors="coerce").dropna()
    if len(prices) < 30:
        raise ValueError("At least 30 price rows are needed to estimate option volatility.")

    log_returns = np.log(prices / prices.shift(1)).dropna()
    volatility = float(log_returns.std() * np.sqrt(252))
    if not np.isfinite(volatility) or volatility <= 0:
        raise ValueError("Could not estimate volatility from this stock data.")
    return volatility


def black_scholes_price(spot, strike, days_to_expiry, risk_free_rate, volatility, option_type):
    if spot <= 0:
        raise ValueError("Spot price must be greater than 0.")
    if strike <= 0:
        raise ValueError("Strike price must be greater than 0.")
    if days_to_expiry <= 0:
        raise ValueError("Days to expiry must be greater than 0.")
    if volatility <= 0:
        raise ValueError("Volatility must be greater than 0.")

    time_to_expiry = days_to_expiry / 365
    sqrt_time = math.sqrt(time_to_expiry)
    d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * volatility ** 2) * time_to_expiry) / (volatility * sqrt_time)
    d2 = d1 - volatility * sqrt_time
    discount = math.exp(-risk_free_rate * time_to_expiry)

    if option_type == "call":
        value = spot * standard_normal_cdf(d1) - strike * discount * standard_normal_cdf(d2)
    else:
        value = strike * discount * standard_normal_cdf(-d2) - spot * standard_normal_cdf(-d1)

    return max(0, value), d1, d2


def compare_option_prices(model_price, market_price):
    if market_price is None:
        return {
            "difference": None,
            "differencePercent": None,
            "view": "Real price unavailable",
        }

    difference = market_price - model_price
    difference_percent = None if model_price == 0 else (difference / model_price) * 100

    if difference_percent is not None and abs(difference_percent) <= 2:
        view = "Near fair value"
    elif difference > 0:
        view = "Market price is higher"
    else:
        view = "Market price is lower"

    return {
        "difference": as_float(difference),
        "differencePercent": as_float(difference_percent),
        "view": view,
    }


def usable_option_price(row):
    last_price = as_float(row.get("lastPrice"))
    bid = as_float(row.get("bid"))
    ask = as_float(row.get("ask"))

    if last_price is not None and last_price > 0:
        return last_price, "last price"
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return round((bid + ask) / 2, 4), "bid/ask midpoint"
    if ask is not None and ask > 0:
        return ask, "ask"
    if bid is not None and bid > 0:
        return bid, "bid"
    return None, "unavailable"


def fetch_market_option_quote(ticker, option_type, strike, days_to_expiry):
    ticker_obj = yf.Ticker(ticker)
    expirations = list(ticker_obj.options or [])
    if not expirations:
        raise ValueError("No option chain is available for this ticker.")

    today = pd.Timestamp.now(tz="UTC").tz_convert(None).normalize()
    target_expiry = today + timedelta(days=days_to_expiry)
    expiration = min(
        expirations,
        key=lambda item: abs((pd.to_datetime(item) - target_expiry).days),
    )

    chain = ticker_obj.option_chain(expiration)
    table = chain.calls if option_type == "call" else chain.puts
    if table.empty:
        raise ValueError(f"No {option_type} option chain is available for {expiration}.")

    table = table.copy()
    table["strikeDistance"] = (table["strike"] - strike).abs()
    selected = table.sort_values("strikeDistance").iloc[0]
    market_price, source = usable_option_price(selected)
    if market_price is None:
        raise ValueError("The nearest option has no usable bid, ask, or last price.")

    expiry_date = pd.to_datetime(expiration)
    actual_days = max(1, int((expiry_date - today).days))

    return {
        "marketPrice": float(market_price),
        "source": source,
        "expirationDate": expiry_date.strftime("%Y-%m-%d"),
        "daysToExpiry": actual_days,
        "strike": float(selected["strike"]),
        "lastPrice": as_float(selected.get("lastPrice")),
        "bid": as_float(selected.get("bid")),
        "ask": as_float(selected.get("ask")),
        "contractSymbol": str(selected.get("contractSymbol", "")),
    }


def clean_download(data):
    if data.empty:
        raise ValueError("No market data returned. Try another ticker or period.")
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    data = data.reset_index()
    if "Date" not in data.columns and "Datetime" in data.columns:
        data = data.rename(columns={"Datetime": "Date"})
    data["Date"] = pd.to_datetime(data["Date"]).dt.tz_localize(None)
    return data.dropna(subset=["Date"]).sort_values("Date")


def get_data(ticker, period="1y", interval="1d"):
    data = yf.download(
        ticker,
        period=period,
        interval=interval,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    return clean_download(data)


def add_features(data):
    frame = data.copy()
    frame["Return"] = frame["Close"].pct_change()
    frame["MA5"] = frame["Close"].rolling(5).mean()
    frame["MA10"] = frame["Close"].rolling(10).mean()
    frame["MA20"] = frame["Close"].rolling(20).mean()
    frame["Volatility"] = frame["Return"].rolling(10).std()
    frame["Target"] = (frame["Close"].shift(-1) > frame["Close"]).astype(int)
    return frame.dropna().reset_index(drop=True)


def run_signal_models(data):
    frame = add_features(data)
    if len(frame) < 40:
        raise ValueError("At least 40 valid rows are needed for the signal models.")

    features = ["Return", "MA5", "MA10", "MA20", "Volatility"]
    x = frame[features]
    y = frame["Target"]

    scaler = StandardScaler()
    x_scaled = scaler.fit_transform(x)
    x_train = x_scaled[:-1]
    y_train = y.iloc[:-1]
    x_test = x_scaled[-1].reshape(1, -1)

    svm = SVC(probability=True, random_state=42).fit(x_train, y_train)
    mlp = MLPClassifier(hidden_layer_sizes=(32, 16), max_iter=1200, random_state=42).fit(x_train, y_train)
    mlr = LogisticRegression(max_iter=1200, random_state=42).fit(x_train, y_train)
    gmm = GaussianMixture(n_components=2, random_state=42).fit(x_train)

    svm_p = int(svm.predict(x_test)[0])
    mlp_p = int(mlp.predict(x_test)[0])
    mlr_p = int(mlr.predict(x_test)[0])
    gmm_cluster = int(gmm.predict(x_test)[0])

    hmm_state = None
    if GaussianHMM is not None:
        hmm = GaussianHMM(n_components=2, covariance_type="diag", n_iter=250, random_state=42)
        hmm.fit(x_train)
        hmm_state = int(hmm.predict(x_test)[0])

    recent_volatility = float(frame["Volatility"].tail(10).mean())
    volatility_limit = float(frame["Volatility"].quantile(0.75))
    high_risk_regime = recent_volatility > volatility_limit

    buy_votes = svm_p + mlp_p + mlr_p
    if high_risk_regime and buy_votes < 3:
        decision = "NO TRADE"
    elif buy_votes >= 2:
        decision = "BUY"
    else:
        decision = "SELL"

    confidence = max(
        float(svm.predict_proba(x_test)[0].max()),
        float(mlp.predict_proba(x_test)[0].max()),
        float(mlr.predict_proba(x_test)[0].max()),
    )

    return {
        "decision": decision,
        "confidence": round(confidence * 100, 2),
        "buyVotes": int(buy_votes),
        "svm": "BUY" if svm_p else "SELL",
        "mlp": "BUY" if mlp_p else "SELL",
        "mlr": "BUY" if mlr_p else "SELL",
        "gmmCluster": gmm_cluster,
        "hmmState": hmm_state,
        "regime": "High volatility" if high_risk_regime else "Normal",
    }


def mean_absolute_percentage_error(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    mask = actual != 0
    if not mask.any():
        return None
    return float(np.mean(np.abs((actual[mask] - predicted[mask]) / actual[mask])) * 100)


def metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    errors = actual - predicted
    return {
        "mae": round(float(np.mean(np.abs(errors))), 4),
        "rmse": round(float(np.sqrt(np.mean(errors ** 2))), 4),
        "mape": None if mean_absolute_percentage_error(actual, predicted) is None else round(mean_absolute_percentage_error(actual, predicted), 4),
    }


def linear_forecast(values, horizon):
    values = np.asarray(values, dtype=float)
    x = np.arange(len(values))
    slope, intercept = np.polyfit(x, values, 1)
    future_x = np.arange(len(values), len(values) + horizon)
    fitted = intercept + slope * x
    return intercept + slope * future_x, values - fitted


def moving_average_forecast(values, horizon, window=10):
    values = np.asarray(values, dtype=float)
    window = min(max(3, window), len(values))
    prediction = float(np.mean(values[-window:]))
    fitted = []
    for index in range(len(values)):
        if index == 0:
            fitted.append(values[index])
        else:
            start = max(0, index - window)
            fitted.append(float(np.mean(values[start:index])))
    return np.repeat(prediction, horizon), values - np.asarray(fitted)


def exponential_smoothing_forecast(values, horizon):
    values = np.asarray(values, dtype=float)
    best_alpha = 0.3
    best_error = float("inf")
    best_level = values[0]
    best_fitted = np.repeat(values[0], len(values))

    for alpha in np.arange(0.05, 0.96, 0.05):
        level = values[0]
        fitted = [level]
        error = 0.0
        for index in range(1, len(values)):
            fitted.append(level)
            error += float((values[index] - level) ** 2)
            level = alpha * values[index] + (1 - alpha) * level
        if error < best_error:
            best_alpha = float(alpha)
            best_error = error
            best_level = float(level)
            best_fitted = np.asarray(fitted)

    return np.repeat(best_level, horizon), values - best_fitted, best_alpha


def forecast_by_method(values, horizon, method):
    if method == "linear_trend":
        forecast, residuals = linear_forecast(values, horizon)
        return forecast, residuals, {}
    if method == "moving_average":
        forecast, residuals = moving_average_forecast(values, horizon)
        return forecast, residuals, {"window": min(10, len(values))}
    forecast, residuals, alpha = exponential_smoothing_forecast(values, horizon)
    return forecast, residuals, {"alpha": round(alpha, 2)}


def create_forecast(data, price_column="Close", horizon=12, method="auto"):
    if price_column not in data.columns:
        raise ValueError(f"{price_column} is not available for this ticker.")

    series = data[["Date", price_column]].dropna().copy()
    series[price_column] = pd.to_numeric(series[price_column], errors="coerce")
    series = series.dropna()

    if len(series) < 40:
        raise ValueError("At least 40 valid price rows are needed for forecasting.")

    values = series[price_column].to_numpy(dtype=float)
    holdout = min(max(5, horizon), 20, max(5, len(values) // 5))
    methods = ["exponential_smoothing", "moving_average", "linear_trend"] if method == "auto" else [method]
    evaluations = []

    for name in methods:
        train = values[:-holdout]
        actual = values[-holdout:]
        predicted, _, _ = forecast_by_method(train, holdout, name)
        evaluations.append({
            "method": name,
            "methodLabel": METHOD_LABELS.get(name, name),
            "metrics": metrics(actual, predicted),
        })

    chosen = min(evaluations, key=lambda item: item["metrics"]["rmse"])
    forecast_values, residuals, params = forecast_by_method(values, horizon, chosen["method"])
    residual_std = float(np.std(residuals)) if len(residuals) else 0.0

    last_date = pd.to_datetime(series["Date"].iloc[-1])
    future_dates = pd.bdate_range(last_date + pd.offsets.BDay(1), periods=horizon)
    forecast_rows = []
    for index, (date, value) in enumerate(zip(future_dates, forecast_values), start=1):
        spread = 1.96 * residual_std * np.sqrt(1 + index * 0.08)
        forecast_rows.append({
            "date": date.strftime("%Y-%m-%d"),
            "forecast": as_float(value),
            "lower": as_float(max(0, value - spread)),
            "upper": as_float(value + spread),
        })

    history = [
        {"date": row["Date"].strftime("%Y-%m-%d"), "value": as_float(row[price_column])}
        for _, row in series.tail(251).iterrows()
    ]

    return {
        "method": chosen["method"],
        "methodLabel": chosen["methodLabel"],
        "frequency": "Daily",
        "metrics": chosen["metrics"],
        "evaluations": evaluations,
        "history": history,
        "forecast": forecast_rows,
        "params": params,
        "diagnostics": {
            "rowCount": int(len(series)),
            "firstDate": series["Date"].iloc[0].strftime("%Y-%m-%d"),
            "lastDate": series["Date"].iloc[-1].strftime("%Y-%m-%d"),
            "residualStdDev": round(residual_std, 4),
        },
    }


@app.route("/api/forecast/<ticker>")
def forecast_api(ticker):
    try:
        horizon = max(1, min(60, int(request.args.get("horizon", 12))))
        period = request.args.get("period", "1y")
        price_column = request.args.get("price", "Close")
        method = request.args.get("method", "auto")
        if method not in METHOD_LABELS:
            method = "auto"

        data = get_data(ticker, period=period)
        forecast = create_forecast(data, price_column=price_column, horizon=horizon, method=method)
        signal = run_signal_models(data)

        latest = data.dropna(subset=[price_column]).iloc[-1]
        payload = {
            "ticker": ticker.upper(),
            "priceColumn": price_column,
            "latestPrice": as_float(latest[price_column]),
            "latestDate": latest["Date"].strftime("%Y-%m-%d"),
            "decision": signal["decision"],
            "signal": signal,
            **forecast,
        }
        log_event(
            "forecast",
            ticker=ticker.upper(),
            decision=payload["decision"],
            method=payload["methodLabel"],
            metric_rmse=payload["metrics"].get("rmse"),
            metric_mape=payload["metrics"].get("mape"),
            details={
                "priceColumn": price_column,
                "period": period,
                "horizon": horizon,
                "latestPrice": payload["latestPrice"],
                "rowCount": payload["diagnostics"]["rowCount"],
            },
        )
        return jsonify(payload)
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/option-price/<ticker>")
def option_price_api(ticker):
    try:
        option_type = request.args.get("optionType", "call").lower()
        if option_type not in OPTION_TYPES:
            raise ValueError("Option type must be call or put.")

        period = request.args.get("period", "1y")
        price_column = request.args.get("price", "Close")
        strike = float(request.args.get("strike", 0))
        days_to_expiry = int(request.args.get("days", 30))
        risk_free_rate = float(request.args.get("riskFreeRate", 5)) / 100
        market_price_text = request.args.get("marketPrice", "").strip()
        market_price = float(market_price_text) if market_price_text else None
        market_quote = None
        market_error = None

        data = get_data(ticker, period=period)
        if price_column not in data.columns:
            raise ValueError(f"{price_column} is not available for this ticker.")

        latest = data.dropna(subset=[price_column]).iloc[-1]
        spot = float(latest[price_column])
        if strike <= 0:
            strike = spot

        requested_strike = strike
        requested_days_to_expiry = days_to_expiry

        if market_price is None:
            try:
                market_quote = fetch_market_option_quote(
                    ticker=ticker,
                    option_type=option_type,
                    strike=strike,
                    days_to_expiry=days_to_expiry,
                )
                market_price = market_quote["marketPrice"]
                strike = market_quote["strike"]
                days_to_expiry = market_quote["daysToExpiry"]
            except Exception as quote_error:
                market_error = str(quote_error)

        volatility = historical_volatility(data, price_column=price_column)
        model_price, d1, d2 = black_scholes_price(
            spot=spot,
            strike=strike,
            days_to_expiry=days_to_expiry,
            risk_free_rate=risk_free_rate,
            volatility=volatility,
            option_type=option_type,
        )
        comparison = compare_option_prices(model_price, market_price)

        intrinsic_value = max(0, spot - strike) if option_type == "call" else max(0, strike - spot)
        time_value = model_price - intrinsic_value

        payload = {
            "ticker": ticker.upper(),
            "optionType": option_type.upper(),
            "priceColumn": price_column,
            "latestDate": latest["Date"].strftime("%Y-%m-%d"),
            "spot": as_float(spot),
            "strike": as_float(strike),
            "requestedStrike": as_float(requested_strike),
            "daysToExpiry": days_to_expiry,
            "requestedDaysToExpiry": requested_days_to_expiry,
            "expirationDate": market_quote["expirationDate"] if market_quote else None,
            "riskFreeRate": as_float(risk_free_rate * 100),
            "volatility": as_float(volatility * 100),
            "blackScholesValue": as_float(model_price),
            "realOptionPrice": as_float(market_price) if market_price is not None else None,
            "realOptionSource": market_quote["source"] if market_quote else ("manual input" if market_price_text else None),
            "realOptionError": market_error,
            "contractSymbol": market_quote["contractSymbol"] if market_quote else None,
            "bid": market_quote["bid"] if market_quote else None,
            "ask": market_quote["ask"] if market_quote else None,
            "lastPrice": market_quote["lastPrice"] if market_quote else None,
            "intrinsicValue": as_float(intrinsic_value),
            "timeValue": as_float(max(0, time_value)),
            "d1": as_float(d1),
            "d2": as_float(d2),
            **comparison,
        }
        log_event(
            "option_price",
            ticker=ticker.upper(),
            option_type=payload["optionType"],
            black_scholes_value=payload["blackScholesValue"],
            real_option_price=payload["realOptionPrice"],
            difference=payload["difference"],
            difference_percent=payload["differencePercent"],
            details={
                "spot": payload["spot"],
                "strike": payload["strike"],
                "daysToExpiry": payload["daysToExpiry"],
                "expirationDate": payload["expirationDate"],
                "source": payload["realOptionSource"],
                "view": payload["view"],
                "contractSymbol": payload["contractSymbol"],
            },
        )
        return jsonify(payload)
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/analytics")
def analytics_api():
    try:
        total = query_one("SELECT COUNT(*) AS count FROM analysis_events").get("count", 0)
        forecasts = query_one("SELECT COUNT(*) AS count FROM analysis_events WHERE event_type = 'forecast'").get("count", 0)
        options = query_one("SELECT COUNT(*) AS count FROM analysis_events WHERE event_type = 'option_price'").get("count", 0)
        unique_tickers = query_one("SELECT COUNT(DISTINCT ticker) AS count FROM analysis_events WHERE ticker IS NOT NULL").get("count", 0)
        last_run = query_one("SELECT created_at FROM analysis_events ORDER BY id DESC LIMIT 1").get("created_at")

        top_tickers = query_all(
            """
            SELECT ticker, COUNT(*) AS runs
            FROM analysis_events
            WHERE ticker IS NOT NULL
            GROUP BY ticker
            ORDER BY runs DESC, ticker ASC
            LIMIT 8
            """
        )
        decisions = query_all(
            """
            SELECT decision, COUNT(*) AS runs
            FROM analysis_events
            WHERE decision IS NOT NULL
            GROUP BY decision
            ORDER BY runs DESC
            """
        )
        option_summary = query_one(
            """
            SELECT
                AVG(black_scholes_value) AS avgBlackScholes,
                AVG(real_option_price) AS avgRealPrice,
                AVG(difference_percent) AS avgDifferencePercent
            FROM analysis_events
            WHERE event_type = 'option_price'
            """
        )
        recent = query_all(
            """
            SELECT id, created_at, event_type, ticker, decision, method, metric_rmse,
                   metric_mape, option_type, black_scholes_value, real_option_price,
                   difference, difference_percent, details
            FROM analysis_events
            ORDER BY id DESC
            LIMIT 25
            """
        )

        for row in recent:
            try:
                row["details"] = json.loads(row.get("details") or "{}")
            except Exception:
                row["details"] = {}

        return jsonify({
            "summary": {
                "totalRuns": total,
                "forecasts": forecasts,
                "optionPrices": options,
                "uniqueTickers": unique_tickers,
                "lastRun": last_run,
            },
            "topTickers": top_tickers,
            "decisions": decisions,
            "optionSummary": option_summary,
            "recent": recent,
        })
    except Exception as error:
        return jsonify({"error": str(error)}), 400


@app.route("/api/analytics/export.csv")
def analytics_export_api():
    rows = query_all(
        """
        SELECT created_at, event_type, ticker, decision, method, metric_rmse,
               metric_mape, option_type, black_scholes_value, real_option_price,
               difference, difference_percent, details
        FROM analysis_events
        ORDER BY id DESC
        """
    )
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "created_at", "event_type", "ticker", "decision", "method",
            "metric_rmse", "metric_mape", "option_type", "black_scholes_value",
            "real_option_price", "difference", "difference_percent", "details",
        ],
    )
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=financial_forecast_analytics.csv"},
    )


@app.route("/next_signal/<ticker>")
def next_signal(ticker):
    try:
        data = get_data(ticker, period="1y")
        return jsonify(run_signal_models(data))
    except Exception as error:
        return jsonify({"error": str(error)}), 400


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
