from fastapi.testclient import TestClient
from argus.cortex import create_app


def ask(question="Did the promotion earn more?", language="en", **config):
    return TestClient(create_app(**config)).post(
        "/review", json={"question": question, "language": language}
    )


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


def test_operations_gets_only_stockouts():
    assert ask(role="operations").status_code == 403
    result = ask("stockouts", role="operations").json()
    assert result["changes"] == {"stockout_pp": 4}
    assert "profit" not in str(result)
    assert ask(role="unassigned").status_code == 403
    assert (
        TestClient(create_app(role="operations"))
        .post("/review", json={"question": "profit", "role": "director"})
        .status_code
        == 422
    )


import pytest
from argus.cortex import local


@pytest.mark.parametrize(
    "rows",
    [
        [],
        local()[:1],
        local() * 2,
        [local()[0]] * 2,
        [local()[0], (*local()[1][:4], "pending")],
    ],
)
def test_bad_snapshot(rows):
    assert ask(source=lambda: rows).status_code == 503


def test_zero_denominator():
    data = local()
    data[0] = (data[0][0], 0, 0, 3, "closed")
    changes = ask(source=lambda: data).json()["changes"]
    assert changes["margin_bps"] is None and changes["sales_pct"] is None


def test_withdrawal_during_query(tmp_path, caplog):
    stop = tmp_path / "withdraw"

    def read():
        stop.touch()
        return local()

    with caplog.at_level("INFO", logger="cortex"):
        response = ask("promotion REVIEW_PRIVATE", source=read, withdraw=stop)
    assert response.status_code == 503
    assert response.headers["x-decision-id"] in caplog.text
    assert "REVIEW_PRIVATE" not in caplog.text
    assert "changes" not in response.text


def test_browser_and_bilingual_review():
    ui = TestClient(create_app()).get("/")
    assert ui.status_code == 200 and "Cortex" in ui.text
    result = ask("La promotion a-t-elle rapporté davantage ?", language="fr").json()
    assert result["changes"] == ask().json()["changes"]
    assert "semaines" in result["answer"]
    assert ask("Quel est le cours de demain ?").status_code == 400
    assert ask("ruptures de stock", role="operations").status_code == 200
