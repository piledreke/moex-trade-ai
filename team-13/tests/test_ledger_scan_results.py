from storage.ledger import Ledger


def test_save_scan_result(tmp_path):
    ledger = Ledger(str(tmp_path / "scan.sqlite3"))
    ledger.save_scan_result(
        ticker="SBER",
        news_signal={"signal": "POSITIVE"},
        tech_recommendation={"technical_score": 70},
        buy_considered=1,
        composite_score=65.0,
        decision="shortlist",
        rejection_reason="",
    )
    rows = ledger.recent_scan_results(5)
    assert len(rows) == 1
    assert rows[0]["ticker"] == "SBER"
    assert rows[0]["buy_considered"] == 1
