from unittest.mock import patch

import requests

from clients.tech_advisor_client import TechAdvisorClient


@patch(
    "clients.tech_advisor_client.requests.post",
    side_effect=requests.ConnectionError("service down"),
)
def test_buy_check_denied_when_down(_mock_post):
    client = TechAdvisorClient("http://127.0.0.1:8080", timeout=0.1)
    resp = client.buy_check("SBER", "Test", 0.5, 0.7, "reason", 50000)
    assert resp["recommended_action"] == "DO_NOT_BUY"
    assert resp["allow_action"] is False


@patch(
    "clients.tech_advisor_client.requests.post",
    side_effect=requests.ConnectionError("service down"),
)
def test_exit_check_hold_when_down(_mock_post):
    client = TechAdvisorClient("http://127.0.0.1:8080", timeout=0.1)
    resp = client.exit_check("SBER", "Test")
    assert resp["recommended_action"] == "HOLD_POSITION"


@patch("clients.tech_advisor_client.requests.post")
def test_buy_check_success(mock_post):
    mock_post.return_value.json.return_value = {
        "recommended_action": "BUY",
        "allow_action": True,
        "confidence": 0.8,
        "recommended_cash_rub": 25000,
    }
    mock_post.return_value.raise_for_status = lambda: None
    client = TechAdvisorClient("http://localhost:8080")
    resp = client.buy_check("SBER", "Test", 0.5, 0.7, "reason", 50000)
    assert resp["recommended_action"] == "BUY"
