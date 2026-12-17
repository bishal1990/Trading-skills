"""Runtime configuration loaded from environment variables.

Safety: the agent runs in paper mode unless BOTH `TRADING_MODE=live` and
`ALLOW_LIVE_TRADING=I_UNDERSTAND_THE_RISK` are set, and even then the first
live run is a dry run until `LIVE_DRY_RUN=false` is set explicitly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

DEFAULT_BENCHMARKS = ("SPY", "QQQ")
DEFAULT_WATCHLIST = ("SPY", "QQQ", "NVDA", "TSLA", "AAPL", "AMD", "META", "MSFT", "AMZN", "PLTR")

LIVE_OVERRIDE_PHRASE = "I_UNDERSTAND_THE_RISK"


class LiveTradingNotAllowed(RuntimeError):
    pass


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _env_int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _env_bool(name: str, default: bool) -> bool:
    return _env(name, "true" if default else "false").lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if not raw:
        return default
    return tuple(t.strip().upper() for t in raw.split(",") if t.strip())


def _parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


@dataclass(frozen=True)
class Settings:
    # --- safety ---
    trading_mode: str = "paper"
    live_dry_run: bool = True

    # --- universe ---
    benchmarks: tuple[str, ...] = DEFAULT_BENCHMARKS
    watchlist: tuple[str, ...] = DEFAULT_WATCHLIST

    # --- time gates (ET) ---
    opening_buffer_mins: int = 15
    midday_start: time = time(11, 30)
    midday_end: time = time(13, 30)
    late_cutoff: time = time(15, 30)
    flatten_time: time = time(15, 50)
    bar_settle_seconds: int = 3
    macro_blackout_mins: int = 15
    earnings_lookahead_hours: int = 24

    # --- regime ---
    regime_mode: str = "one"  # "one" | "both"
    steep_slope_atr_frac: float = 0.10  # VWAP move per bar > 0.10*ATR counts as "steep"

    # --- levels ---
    level_proximity_pct: float = 0.0015
    level_proximity_atr: float = 0.25

    # --- volume / extension ---
    rvol_min: float = 1.2
    rvol_midday_min: float = 1.5
    rvol_lookback: int = 20
    atr_period: int = 14
    max_vwap_ext_atr: float = 2.0

    # --- strategy ---
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    rsi_call_min: float = 50.0
    rsi_call_max: float = 72.0
    rsi_put_min: float = 28.0
    rsi_put_max: float = 50.0

    # --- options / risk ---
    target_delta: float = 0.45
    max_spread_pct: float = 0.10
    default_iv: float = 0.35
    risk_free_rate: float = 0.04
    account_size: float = 25_000.0
    risk_per_trade_pct: float = 0.01
    max_contracts: int = 10
    max_open_positions: int = 3
    max_daily_loss_pct: float = 0.03
    stop_loss_pct: float = 0.30
    take_profit_pct: float = 0.50
    slippage_pct: float = 0.02

    # --- io ---
    db_path: str = "data/signal_agent.sqlite"
    events_path: str = "config/events.yaml"
    data_provider: str = "alpaca"  # "alpaca" | "synthetic"
    alpaca_key_id: str = ""
    alpaca_secret_key: str = ""
    alpaca_data_feed: str = "iex"
    notifier: str = "console"  # "console" | "bluebubbles" | "osascript" | "webhook"
    imessage_recipient: str = ""
    bluebubbles_url: str = ""
    bluebubbles_password: str = ""
    webhook_url: str = ""

    extra: dict = field(default_factory=dict)

    @property
    def is_paper(self) -> bool:
        return self.trading_mode == "paper"

    @classmethod
    def from_env(cls) -> "Settings":
        mode = _env("TRADING_MODE", "paper").lower()
        if mode not in {"paper", "live"}:
            raise ValueError(f"TRADING_MODE must be 'paper' or 'live', got {mode!r}")
        if mode == "live" and _env("ALLOW_LIVE_TRADING", "") != LIVE_OVERRIDE_PHRASE:
            raise LiveTradingNotAllowed(
                "TRADING_MODE=live requires ALLOW_LIVE_TRADING=" + LIVE_OVERRIDE_PHRASE
            )
        regime_mode = _env("REGIME_MODE", "one").lower()
        if regime_mode not in {"one", "both"}:
            raise ValueError("REGIME_MODE must be 'one' or 'both'")
        return cls(
            trading_mode=mode,
            live_dry_run=_env_bool("LIVE_DRY_RUN", True),
            benchmarks=_env_list("BENCHMARKS", DEFAULT_BENCHMARKS),
            watchlist=_env_list("WATCHLIST", DEFAULT_WATCHLIST),
            opening_buffer_mins=_env_int("OPENING_BUFFER_MINS", 15),
            midday_start=_parse_hhmm(_env("MIDDAY_START", "11:30")),
            midday_end=_parse_hhmm(_env("MIDDAY_END", "13:30")),
            late_cutoff=_parse_hhmm(_env("LATE_CUTOFF", "15:30")),
            flatten_time=_parse_hhmm(_env("FLATTEN_TIME", "15:50")),
            bar_settle_seconds=_env_int("BAR_SETTLE_SECONDS", 3),
            macro_blackout_mins=_env_int("MACRO_BLACKOUT_MINS", 15),
            regime_mode=regime_mode,
            rvol_min=_env_float("RVOL_MIN", 1.2),
            rvol_midday_min=_env_float("RVOL_MIDDAY_MIN", 1.5),
            max_vwap_ext_atr=_env_float("MAX_VWAP_EXT_ATR", 2.0),
            target_delta=_env_float("TARGET_DELTA", 0.45),
            account_size=_env_float("ACCOUNT_SIZE", 25_000.0),
            risk_per_trade_pct=_env_float("RISK_PER_TRADE_PCT", 0.01),
            max_open_positions=_env_int("MAX_OPEN_POSITIONS", 3),
            max_daily_loss_pct=_env_float("MAX_DAILY_LOSS_PCT", 0.03),
            stop_loss_pct=_env_float("STOP_LOSS_PCT", 0.30),
            take_profit_pct=_env_float("TAKE_PROFIT_PCT", 0.50),
            db_path=_env("DB_PATH", "data/signal_agent.sqlite"),
            events_path=_env("EVENTS_PATH", "config/events.yaml"),
            data_provider=_env("DATA_PROVIDER", "alpaca").lower(),
            alpaca_key_id=_env("ALPACA_API_KEY_ID", ""),
            alpaca_secret_key=_env("ALPACA_API_SECRET_KEY", ""),
            alpaca_data_feed=_env("ALPACA_DATA_FEED", "iex"),
            notifier=_env("NOTIFIER", "console").lower(),
            imessage_recipient=_env("IMESSAGE_RECIPIENT", ""),
            bluebubbles_url=_env("BLUEBUBBLES_URL", ""),
            bluebubbles_password=_env("BLUEBUBBLES_PASSWORD", ""),
            webhook_url=_env("WEBHOOK_URL", ""),
        )
