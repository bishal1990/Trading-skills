# Minervini S&P 500 Agent (`CLAUDE.md`)

Working notes for anyone (human or Claude) changing this repo. The README covers setup and the rules.

## Non-negotiables
* `TRADING_MODE=paper` by default. Live mode needs `ALLOW_LIVE_TRADING=I_UNDERSTAND_THE_RISK`
  and still runs as a dry run (`DryRunBroker`) until `LIVE_DRY_RUN=false`. Never weaken this guard.
* Only S&P 500 companies are bought (`universe.py`). SPY is read for the market trend, never bought.
* Signals use completed daily bars; position management uses completed 5m bars. No lookahead.
* All order code talks to `broker.base.BrokerClient`; never call a broker API directly.
* No personal data (phone numbers, emails, keys) in the repo; everything comes from `.env`.

## How it fits together
* `Engine.scan` (16:30 ET) judges every company and writes orders to the `pending` table.
* `Engine.monitor` (every 5 min) fills them the next session and calls `apply_bar` for each position.
* `backtest.py` calls the same `scan_day`, `fill_pending` and `apply_bar`, so a rule changed in one
  place changes in both. Don't add trading rules to `backtest.py`.
* `Position.checked_until` marks the bars already applied, so downtime never skips a stop.
* Daily volume must come from the SIP feed. IEX volume is too thin for the breakout rule.

## Which numbers are Minervini's
The trend template and the 7-8% maximum stop are his published rules. The numbers in
`find_base`, the 1.4x breakout volume, 2R breakeven, 3R half sale and 50-day exit are ours; adjust them in `Settings`.
Fundamentals (earnings, sales, margins) are not implemented.

## Dev loop
```bash
pip install -r requirements-dev.txt
pytest -q
DATA_PROVIDER=synthetic SP500_REFRESH=false DB_PATH=/tmp/sa/db.sqlite PYTHONPATH=src python -m signal_agent scan
```
