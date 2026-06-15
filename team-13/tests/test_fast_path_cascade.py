import config
from agents.schemas import TickerAgentDecision
from agents.ticker_to_intents import ticker_decisions_to_portfolio


def test_fast_path_builds_intents(monkeypatch):
    monkeypatch.setattr(config, "MIN_ORDER_CASH_RUB", 100_000)
    monkeypatch.setattr(config, "MAX_TRADES_PER_CYCLE", 6)
    from tests.commission_fixtures import COMMISSION_OK

    td = TickerAgentDecision(
        secid="SBER",
        action="BUY",
        desired_cash_rub=100_000,
        thesis="momentum",
        **COMMISSION_OK,
    )
    pf = ticker_decisions_to_portfolio(
        [td],
        {"positions": {}, "_allow_buys": True, "_allow_shorts": False},
    )
    assert len(pf.decisions) == 1
    assert pf.decisions[0].cash_rub == 100_000
