from risk import trading_economics as te


def test_net_pnl_calculation():
    gross = 500.0
    net, comm = te.net_pnl_rub(gross, 100_000, 100_500)
    assert comm > 0
    assert 380 < net < 420


def test_round_trip_derived():
    assert abs(te.round_trip_cost_pct() - 0.001) < 1e-9


def test_stop_too_tight():
    assert te.stop_too_tight(0.1)
    assert not te.stop_too_tight(0.5)
