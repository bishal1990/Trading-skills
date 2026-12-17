from .base import BrokerClient, OrderRequest, OrderResult, Position
from .paper import PaperBrokerClient

__all__ = ["BrokerClient", "OrderRequest", "OrderResult", "Position", "PaperBrokerClient", "build_broker"]


def build_broker(settings, db):
    """Paper unless live is explicitly unlocked; live starts as a dry run."""
    if settings.is_paper:
        return PaperBrokerClient(db, settings)
    from .robinhood_mcp import DryRunBroker, RobinhoodMCPClient

    live = RobinhoodMCPClient(settings)
    return DryRunBroker(live, PaperBrokerClient(db, settings)) if settings.live_dry_run else live
