# Intraday Options Signal Agent (`CLAUDE.md`)

Working notes for anyone (human or Claude) changing this repo. The README covers setup.

## Non-negotiables
* `TRADING_MODE=paper` by default. Live mode needs `ALLOW_LIVE_TRADING=I_UNDERSTAND_THE_RISK`
  and still runs as a dry run (`DryRunBroker`) until `LIVE_DRY_RUN=false`. Never weaken this guard.
* Indicators use **completed** 5m candles only (`data.base.completed_bars`). No lookahead, no repainting.
* All strategy code talks to `broker.base.BrokerClient`; never call a broker API directly.
* No personal data (phone numbers, emails, keys) in the repo; everything comes from `.env`.

## Spec summary (implemented in `strategy.py`)
1. **Data quality** – skip missing/stale bars, halted tickers, zero-volume last candle.
2. **Time** – mute 09:30–09:45 (`OPENING_BUFFER_MINS`); midday 11:30–13:30 needs RVOL ≥ 1.5x and
   both SPY and QQQ aligned; no new entries after 15:30 (or 30 min before an early close).
3. **Blackouts** – ±15 min around macro events; skip tickers with earnings today / next 24h.
4. **Trend** – CALL: close > VWAP and VWAP rising over the last 3 bars. PUT: mirror.
5. **Momentum** – CALL: EMA9 > EMA21, RSI 50–72. PUT: EMA9 < EMA21, RSI 28–50.
6. **Trigger** – CALL: candle closes above the prior candle's high and above its open. PUT: mirror.
7. **Regime** – SPY/QQQ above VWAP without a steep down VWAP slope (`REGIME_MODE=one|both`). PUT: mirror.
8. **Key levels** – no CALL within max(0.15%, 0.25×ATR) under PDH/PMH/ORH unless closed above; PUT mirror.
9. **RVOL** – trigger volume ≥ 1.2x prior 20-bar SMA (1.5x midday).
10. **Extension** – skip if |close − VWAP| > 2×ATR(14).

Steps 5–6 and the exit rules below were chosen to complete the spec, whose original text stopped
after the VWAP trend rule. Adjust them in `Settings` / `strategy.py`.

## Paper execution (`engine.py`, `options.py`)
* Contract: SPY/QQQ 0DTE, single stocks nearest Friday ≥ 1 day out; strike nearest |Δ| 0.45, spread ≤ 10%.
* Size: risk 1% of `ACCOUNT_SIZE` against a 30% premium stop, 1–10 contracts.
* Limits: 3 open positions, one per underlying, stop entries after −3% realized on the day.
* Exits each bar: −30% premium stop, +50% target, underlying closes back across VWAP, 15:50 flatten.

## Dev loop
```bash
pip install -r requirements-dev.txt
pytest -q
DATA_PROVIDER=synthetic DB_PATH=/tmp/sa/db.sqlite PYTHONPATH=src python -m signal_agent replay 2026-12-16
```
