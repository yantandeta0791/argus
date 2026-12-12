from fastapi.testclient import TestClient
from argus.cortex import create_app


def ask(question="Did the promotion earn more?", **config):
    return TestClient(create_app(**config)).post("/review", json={"question": question})


def test_trade_bridge():
    result = ask().json()
    assert result["changes"] == {
        "sales_pct": 10,
        "profit_cad": -14000,
        "margin_bps": -400,
        "sales_effect_cad": 30000,
        "rate_effect_cad": -44000,
        "stockout_pp": 4,
    }
    assert result["release"] == "demo-v1"
    assert result["scope"] == "Ontario · Retail · Office"
    assert result["weeks"] == ["2026-W40", "2026-W41"]
    assert "caus" in result["answer"].lower()
