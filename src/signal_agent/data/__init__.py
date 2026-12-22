from .base import MarketDataProvider, completed_bars
from .synthetic import SyntheticDataProvider

__all__ = ["MarketDataProvider", "SyntheticDataProvider", "completed_bars", "build_provider"]


def build_provider(settings):
    if settings.data_provider == "synthetic":
        return SyntheticDataProvider()
    if settings.data_provider == "alpaca":
        from .alpaca import AlpacaDataProvider

        return AlpacaDataProvider(settings.alpaca_key_id, settings.alpaca_secret_key, settings.daily_feed, settings.intraday_feed)
    raise ValueError(f"Unknown DATA_PROVIDER {settings.data_provider!r}")
