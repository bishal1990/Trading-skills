# Minervini S&P 500 Agent

A scanner and **paper** trading engine based on Mark Minervini's published approach. After each
close it checks every S&P 500 company for a Stage 2 uptrend and a volatility contraction pattern
(VCP), buys confirmed breakouts the next session, manages the stops, and sends a daily report.
It trades shares, long only.

> Paper trading only. `TRADING_MODE=paper` is the default and is pinned in `docker-compose.yml`.
> Nothing here is investment advice, and this project is not affiliated with Mark Minervini.

## Quick start

```bash
cp .env.example .env          # add Alpaca paper keys (free) for market data
docker compose up -d --build
docker compose logs -f
```

Offline smoke test (no keys, made-up prices):

```bash
pip install -r requirements-dev.txt
DATA_PROVIDER=synthetic SP500_REFRESH=false DB_PATH=/tmp/sa/db.sqlite PYTHONPATH=src python -m signal_agent scan
pytest -q
```

## Commands

| Command | What it does |
| --- | --- |
| `python -m signal_agent run` | Start the scheduler (container default) |
| `python -m signal_agent scan` | Scan the last completed session now and queue orders |
| `python -m signal_agent report [YYYY-MM-DD]` | Print a saved report |
| `python -m signal_agent backtest START END` | Run the same rules over past data |

## Rules

**Trend template (all eight)**

1. Close above the 150- and 200-day averages
2. 150-day above the 200-day
3. 200-day higher than a month (22 sessions) ago
4. 50-day above the 150- and 200-day
5. Close above the 50-day
6. Close at least 30% above the 52-week low
7. Close within 25% of the 52-week high
8. Relative strength rating of at least 70

**Base:** 2 to 6 pullbacks over 15 to 130 sessions, each smaller than the one before. The first is
at most 35% deep, the last at most 10% and at most 60% of the first. Volume over the last 5
sessions is below its 50-day average. The pivot is the high of the last pullback.

**Buy:** a close above the pivot on at least 1.4x average volume, while SPY is above its 50- and
200-day averages. The order fills the next session if the price is between the pivot and 5% above it.

**Risk:** 1.25% of equity per trade, at most 25% of equity in one position and 6 positions, one per
company. The stop goes just under the last pullback's low, 3% to 8% below the entry.

**Sell:** the stop is hit; half at 3 times the initial risk; or the session after a close below the
50-day average. The stop moves up to the entry price at 2 times the initial risk.

The trend template and the 7-8% maximum stop are Minervini's published numbers. He reads bases by eye, so
the base, breakout volume and selling thresholds are this project's choices. All are in `config.py`,
and the main ones are in `.env.example`.

## Schedule (America/New_York, trading days only)

| Time | Job |
| --- | --- |
| 09:35:03 to 15:55:03, every 5 min | Fill queued orders, manage stops and profit-taking |
| 16:30 | Scan all companies, queue orders, send the report |

A scan missed because the machine was off runs at the next session's first check.

## Layout

```
config/sp500.csv      bundled member list, used when the weekly download fails
src/signal_agent/
  config.py           env settings and live-trading guard
  universe.py         S&P 500 member list
  indicators.py       moving averages, 52-week range, relative strength
  strategy.py         trend template, VCP detection, breakout
  risk.py             stop placement and position size
  engine.py           scan, order filling, position management, report
  backtest.py         the same engine on past daily bars
  data/               MarketDataProvider (Alpaca, synthetic)
  broker/             BrokerClient interface, paper ledger, Robinhood MCP stub, DryRunBroker
  scheduler.py        APScheduler wiring
```

## iMessage alerts

A Linux container can't send iMessage on its own. Pick one:

* **BlueBubbles** (works from Docker): run BlueBubbles Server on a Mac, then set
  `NOTIFIER=bluebubbles`, `BLUEBUBBLES_URL`, `BLUEBUBBLES_PASSWORD`, `IMESSAGE_RECIPIENT`.
* **osascript**: run the agent directly on a Mac (not in Docker) with `NOTIFIER=osascript`.
* **webhook**: POST `{recipient, text}` to any relay you run (`NOTIFIER=webhook`, `WEBHOOK_URL`).

## Known limits

* **No proven edge.** On 2014-2018 S&P 500 prices these rules returned -1.2%, -7.3%, -2.6% and +4.7%
  in four one-year runs, against +16.3%, -9.5%, +23.2% and +9.3% for an equal-weight basket.
* **Price and volume only.** Minervini also wants strong earnings, sales and margins. Those are not checked.
* Relative strength is ranked among S&P 500 companies, not the whole market as in IBD's rating.
* Backtests use today's index members, so dropped companies are missing and results are flattered.
* Earnings dates are optional and kept by hand in `config/events.yaml`.
* Dividends are ignored. Splits are detected and the paper position is restated.
* Stops are checked on completed 5-minute IEX bars, so paper fills can differ from real ones.
