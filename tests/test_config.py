import pytest

from signal_agent.config import LiveTradingNotAllowed, Settings


def test_defaults_to_paper(monkeypatch):
    monkeypatch.delenv("TRADING_MODE", raising=False)
    assert Settings.from_env().is_paper


def test_live_requires_override(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "live")
    monkeypatch.delenv("ALLOW_LIVE_TRADING", raising=False)
    with pytest.raises(LiveTradingNotAllowed):
        Settings.from_env()


def test_live_with_override_is_dry_run_by_default(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "live")
    monkeypatch.setenv("ALLOW_LIVE_TRADING", "I_UNDERSTAND_THE_RISK")
    s = Settings.from_env()
    assert not s.is_paper and s.live_dry_run


def test_rejects_unknown_mode(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "yolo")
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize("name, value", [("MAX_STOP_PCT", "0.30"), ("RISK_PER_TRADE_PCT", "0.10")])
def test_rejects_unsafe_risk(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        Settings.from_env()
