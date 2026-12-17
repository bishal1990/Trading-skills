# Intraday Options Signal Agent

A containerized scanner and **paper** options-trading engine for U.S. equities. Every completed
5-minute candle during regular hours it scans a watchlist, runs every pre-trade gate (time of day,
macro/earnings blackouts, SPY/QQQ regime, key levels, RVOL, VWAP extension), simulates option
entries and exits in a local SQLite ledger, and sends alerts plus a post-market journal.

> Paper trading only. `TRADING_MODE=paper` is the default and is pinned in `docker-compose.yml`.
> Nothing here is investment advice.

## Quick start

```bash
cp .env.example .env          # add Alpaca paper keys (free) for market data
docker compose up -d --build  # sleeps outside market hours, wakes on schedule
docker compose logs -f
```

Offline smoke test (no keys, synthetic data):

```bash
pip install -r requirements-dev.txt
DATA_PROVIDER=synthetic DB_PATH=/tmp/sa/db.sqlite PYTHONPATH=src python -m signal_agent replay 2026-12-16
pytest -q
```

## Commands

| Command | What it does |
| --- | --- |
| `python -m signal_agent run` | Start the scheduler (container default) |
| `python -m signal_agent scan-once` | Run one scan now |
| `python -m signal_agent replay YYYY-MM-DD` | Replay a past session bar by bar through every job |
| `python -m signal_agent journal [YYYY-MM-DD]` | Rebuild and send a day's journal |

## Schedule (America/New_York, trading days only)

| Time | Job |
| --- | --- |
| 09:25 | Pre-market: reload events, cache PDH/PDL and PMH/PML |
| 09:45:01 | Cache opening range ORH/ORL (09:30–09:45) |
| 09:35:03 … 15:55:03 | Scan on every completed 5m candle; manage exits |
| 15:50 | Flatten all positions (10 min before the bell on early-close days) |
| 16:05 | Post-market journal (SQLite, `data/journal/DATE.md`, and alert) |

Holidays and early closes come from `pandas_market_calendars` (NYSE).

## Layout

```
src/signal_agent/
  config.py           env settings + live-trading guard
  market_calendar.py  holidays / early closes
  data/               MarketDataProvider (Alpaca v2 bars, synthetic)
  indicators.py       session VWAP, EMA, RSI, ATR, RVOL (no lookahead)
  levels.py           PDH/PDL, PMH/PML, ORH/ORL
  events.py           macro + earnings blackouts from config/events.yaml
  strategy.py         all gates and the entry trigger
  options.py          Black-Scholes, expiry/strike/delta selection
  broker/             BrokerClient interface, PaperBrokerClient, Robinhood MCP stub, DryRunBroker
  engine.py           jobs: premarket, opening range, scan, exits, flatten, journal
  notifier.py         console / BlueBubbles / osascript / webhook
  scheduler.py        APScheduler cron wiring
```

## iMessage alerts

A Linux container can't send iMessage on its own. Pick one:

* **BlueBubbles** (works from Docker): run BlueBubbles Server on a Mac, then set
  `NOTIFIER=bluebubbles`, `BLUEBUBBLES_URL`, `BLUEBUBBLES_PASSWORD`, `IMESSAGE_RECIPIENT`.
* **osascript**: run the agent directly on a Mac (not in Docker) with `NOTIFIER=osascript`.
* **webhook**: POST `{recipient, text}` to any relay you run (`NOTIFIER=webhook`, `WEBHOOK_URL`).

## Known limits

* Option prices are **modelled** with Black-Scholes at `default_iv` (35%) because free data has no
  live option chain; fills are tagged `synthetic` in the ledger. Wire `get_option_chain` to a real
  chain (Alpaca options, Robinhood MCP) before trusting P&L.
* Macro and earnings dates are maintained by hand in `config/events.yaml`.
* Alpaca's free IEX feed has lower volume than the consolidated tape, so RVOL is relative to IEX.
