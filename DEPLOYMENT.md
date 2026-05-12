# Financial Forecast Studio Website

This version is ready to run as a local website or deploy to a hosting service.

## Local Run

```powershell
cd "C:\Users\Aman Kumar\Documents\Codex\2026-04-28\can-you-build-a-entire-system\financial_forecast_studio_black_scholes"
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Public Website Deployment

Use a Python web host such as Render, Railway, or Heroku-compatible hosting.

Recommended settings:

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app`
- Python version: 3.11 or newer

The app reads the host port from the `PORT` environment variable on cloud platforms.

## Owner Analysis

The app stores forecast and option-pricing activity in:

```text
analysis_events.sqlite3
```

Inside the website, open `Analysis Center` to see:

- total runs
- forecast count
- option-pricing count
- popular tickers
- decision mix
- recent analysis runs
- CSV export

## Notes

Yahoo Finance data and option chains are live market-data dependencies. If Yahoo does not provide an option chain for a ticker, the Black-Scholes value still works, but the real option price may show as unavailable.
