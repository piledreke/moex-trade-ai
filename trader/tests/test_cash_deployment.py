import config
from agents.schemas import MarketSessionDossier, PortfolioAgentDecision, TickerAgentDecision
from datetime import datetime, timezone, timedelta
from orchestration.cash_deployment import (
    enrich_portfolio_with_cash_deployment,
    should_deploy_cash,
)


def _session(cash: float, equity: float) -> MarketSessionDossier:
    msk = timezone(timedelta(hours=3))
    return MarketSessionDossier(
        timestamp=datetime.now(msk),
        session_phase="main",
        portfolio_state={
            "cash_rub": cash,
            "equity_rub": equity,
            "_allow_buys": True,
            "positions": {},
        },
        market_overview="",
        tickers=[],
        open_positions=[],
        risk_envelope={"entry_window_ok": True, "min_order_cash_rub": 100_000},
        daily_trade_context={},
    )


def test_should_deploy_cash_high_idle(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_CASH_DEPLOYMENT", True)
    monkeypatch.setattr(config, "MIN_CASH_PCT", 0.05)
    monkeypatch.setattr(config, "CASH_DEPLOY_BUFFER", 0.02)
    monkeypatch.setattr(config, "KILL_SWITCH", False)
    ps = {"cash_rub": 200_000, "equity_rub": 1_000_000, "_allow_buys": True}
    assert should_deploy_cash(ps, {"entry_window_ok": True}) is True


def test_should_not_deploy_low_cash(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_CASH_DEPLOYMENT", True)
    monkeypatch.setattr(config, "MIN_CASH_PCT", 0.05)
    monkeypatch.setattr(config, "CASH_DEPLOY_BUFFER", 0.02)
    ps = {"cash_rub": 50_000, "equity_rub": 1_000_000, "_allow_buys": True}
    assert should_deploy_cash(ps, {"entry_window_ok": True}) is False


def test_enrich_adds_probe_intents(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_CASH_DEPLOYMENT", True)
    monkeypatch.setattr(config, "MIN_CASH_PCT", 0.05)
    monkeypatch.setattr(config, "CASH_DEPLOY_BUFFER", 0.02)
    monkeypatch.setattr(config, "CASH_DEPLOY_UNIVERSE", ["SBER", "LKOH"])
    monkeypatch.setattr(config, "DEFAULT_PROBE_ORDER_CASH_RUB", 100_000)
    monkeypatch.setattr(config, "MIN_ORDER_CASH_RUB", 100_000)
    monkeypatch.setattr(config, "KILL_SWITCH", False)

    session = _session(200_000, 1_000_000)
    td = [
        TickerAgentDecision(secid="SBER", action="WATCH", thesis="wait"),
    ]
    pm = PortfolioAgentDecision(portfolio_comment="idle")
    out = enrich_portfolio_with_cash_deployment(pm, session, td)
    assert len(out.decisions) >= 1
    assert out.decisions[0].action == "BUY"
    assert out.decisions[0].reasoning == "cash_deployment_pass"
