"""Runtime configuration loaded from environment variables.

Safety: the agent runs in paper mode unless BOTH `TRADING_MODE=live` and
`ALLOW_LIVE_TRADING=I_UNDERSTAND_THE_RISK` are set, and even then the first
live run is a dry run until `LIVE_DRY_RUN=false` is set explicitly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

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


@dataclass(frozen=True)
class Settings:
    # --- safety ---
    trading_mode: str = "paper"
    live_dry_run: bool = True

    # --- universe ---
    benchmark: str = "SPY"  # market trend only, never bought
    sp500_path: str = "config/sp500.csv"
    sp500_refresh: bool = True

    # --- trend template ---
    min_above_low_pct: float = 0.30
    max_below_high_pct: float = 0.25
    min_rs_rating: int = 70

    # --- volatility contraction pattern ---
    base_min_days: int = 15
    base_max_days: int = 130
    min_contractions: int = 2
    max_contractions: int = 6
    min_contraction_pct: float = 0.02  # smaller wiggles are noise
    max_base_depth_pct: float = 0.35
    max_final_contraction_pct: float = 0.10
    tightening_ratio: float = 0.60  # last pullback at most 60% as deep as the first

    # --- entry ---
    breakout_volume_ratio: float = 1.4
    max_chase_pct: float = 0.05
    require_market_uptrend: bool = True
    earnings_buffer_days: int = 5

    # --- risk ---
    account_size: float = 25_000.0
    risk_per_trade_pct: float = 0.0125
    max_position_pct: float = 0.25
    max_open_positions: int = 6
    max_stop_pct: float = 0.08
    min_stop_pct: float = 0.03
    breakeven_r: float = 2.0  # move the stop to the entry price at this multiple of initial risk
    partial_r: float = 3.0  # sell half at this multiple
    slippage_pct: float = 0.001

    # --- io ---
    db_path: str = "data/minervini.sqlite"
    events_path: str = "config/events.yaml"
    data_provider: str = "alpaca"  # "alpaca" | "synthetic"
    alpaca_key_id: str = ""
    alpaca_secret_key: str = ""
    daily_feed: str = "sip"
    intraday_feed: str = "iex"
    notifier: str = "console"  # "console" | "bluebubbles" | "osascript" | "webhook"
    imessage_recipient: str = ""
    bluebubbles_url: str = ""
    bluebubbles_password: str = ""
    webhook_url: str = ""

    def __post_init__(self):
        if not 0 < self.min_stop_pct <= self.max_stop_pct <= 0.10:
            raise ValueError("Stops must satisfy 0 < MIN_STOP_PCT <= MAX_STOP_PCT <= 0.10")
        if not 0 < self.risk_per_trade_pct <= 0.025:
            raise ValueError("RISK_PER_TRADE_PCT must be above 0 and at most 0.025")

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
        return cls(
            trading_mode=mode,
            live_dry_run=_env_bool("LIVE_DRY_RUN", True),
            sp500_refresh=_env_bool("SP500_REFRESH", cls.sp500_refresh),
            min_rs_rating=_env_int("MIN_RS_RATING", cls.min_rs_rating),
            breakout_volume_ratio=_env_float("BREAKOUT_VOLUME_RATIO", cls.breakout_volume_ratio),
            max_chase_pct=_env_float("MAX_CHASE_PCT", cls.max_chase_pct),
            require_market_uptrend=_env_bool("REQUIRE_MARKET_UPTREND", cls.require_market_uptrend),
            earnings_buffer_days=_env_int("EARNINGS_BUFFER_DAYS", cls.earnings_buffer_days),
            account_size=_env_float("ACCOUNT_SIZE", cls.account_size),
            risk_per_trade_pct=_env_float("RISK_PER_TRADE_PCT", cls.risk_per_trade_pct),
            max_position_pct=_env_float("MAX_POSITION_PCT", cls.max_position_pct),
            max_open_positions=_env_int("MAX_OPEN_POSITIONS", cls.max_open_positions),
            max_stop_pct=_env_float("MAX_STOP_PCT", cls.max_stop_pct),
            min_stop_pct=_env_float("MIN_STOP_PCT", cls.min_stop_pct),
            breakeven_r=_env_float("BREAKEVEN_R", cls.breakeven_r),
            partial_r=_env_float("PARTIAL_R", cls.partial_r),
            sp500_path=_env("SP500_PATH", cls.sp500_path),
            db_path=_env("DB_PATH", cls.db_path),
            events_path=_env("EVENTS_PATH", cls.events_path),
            data_provider=_env("DATA_PROVIDER", cls.data_provider).lower(),
            alpaca_key_id=_env("ALPACA_API_KEY_ID", ""),
            alpaca_secret_key=_env("ALPACA_API_SECRET_KEY", ""),
            daily_feed=_env("DAILY_FEED", cls.daily_feed),
            intraday_feed=_env("INTRADAY_FEED", cls.intraday_feed),
            notifier=_env("NOTIFIER", "console").lower(),
            imessage_recipient=_env("IMESSAGE_RECIPIENT", ""),
            bluebubbles_url=_env("BLUEBUBBLES_URL", ""),
            bluebubbles_password=_env("BLUEBUBBLES_PASSWORD", ""),
            webhook_url=_env("WEBHOOK_URL", ""),
        )
