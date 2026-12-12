import pytest
from fastapi.testclient import TestClient

from argus.cortex import create_app, local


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
        response = ask("Compare profit", source=read, withdraw=stop)
    assert response.status_code == 503
    assert response.headers["x-decision-id"] in caplog.text
    assert "Compare profit" not in caplog.text
    assert "changes" not in response.text


def test_browser_and_bilingual_review():
    ui = TestClient(create_app()).get("/")
    assert ui.status_code == 200 and "Cortex" in ui.text
    result = ask("La promotion a-t-elle rapporté davantage ?", language="fr").json()
    assert result["changes"] == ask().json()["changes"]
    assert "semaines" in result["answer"]
    assert ask("Quel est le cours de demain ?").status_code == 400
    assert ask("ruptures de stock", role="operations").status_code == 200


def test_warehouse_uses_fixed_sql_and_rejects_partial(monkeypatch):
    import json
    import subprocess

    def cli(args, **kwargs):
        request = json.loads(args[args.index("--json") + 1])
        assert "Compare sales" not in request["statement"]
        assert request["on_wait_timeout"] == "CANCEL"
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload))

    payload = {
        "status": {"state": "SUCCEEDED"},
        "manifest": {"total_row_count": 2, "total_chunk_count": 1},
        "result": {"data_array": [list(map(str, row)) for row in local()]},
    }
    monkeypatch.setattr(subprocess, "run", cli)
    config = {"warehouse": "abc123", "profile": "demo"}
    response = ask("Compare sales", **config)
    assert response.json()["origin"] == "Azure Databricks"
    assert response.json()["changes"] == ask().json()["changes"]
    payload["manifest"]["truncated"] = True
    assert ask(**config).status_code == 503
    payload.clear()
    assert ask(**config).status_code == 503


def test_malformed_measure_is_withheld():
    assert (
        ask(
            source=lambda: [("2026-W40", "NaN", 1, 3, "closed"), local()[1]]
        ).status_code
        == 503
    )


def test_azure_intent_is_advisory(monkeypatch):
    import subprocess

    import httpx

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess([], 0, stdout="synthetic"),
    )

    def post(url, **kw):
        assert url == "https://sandbox.openai.azure.com/openai/v1/chat/completions"
        assert "300000" not in str(kw)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": intent}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", post)
    config = dict(resource="sandbox", deployment="trial")
    intent = "trade"
    assert (
        ask("Did we earn more?", **config).json()["changes"] == ask().json()["changes"]
    )
    assert ask(role="operations", **config).status_code == 403
    intent = "admin"
    assert ask(**config).status_code == 503
    with pytest.raises(ValueError):
        create_app(resource="untrusted.example", deployment="trial")


def test_startup_help():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "argus.cortex", "--help"], capture_output=True, text=True
    )
    assert (
        result.returncode == 0
        and "--warehouse" in result.stdout
        and "--role" in result.stdout
    )


def test_no_reflected_body_or_untrusted_host():
    client = TestClient(create_app())
    bad = client.post(
        "/review", json={"question": "promotion", "private": "DEMO_PRIVATE"}
    )
    assert bad.status_code == 422 and "DEMO_PRIVATE" not in bad.text
    assert client.get("/", headers={"host": "outside.invalid"}).status_code == 400


def test_review_explains_outcome_and_is_bounded():
    assert "fell" in ask().json()["answer"]
    assert ask("Which sales were in Alaska?").status_code == 400
    assert ask("Give me raw customer sales").status_code == 400


def test_director_can_verify_the_bridge():
    data = ask().json()
    assert data["basis"] == [
        {"sales_cad": 1000000, "profit_cad": 300000, "stockout_pct": 3},
        {"sales_cad": 1100000, "profit_cad": 286000, "stockout_pct": 7},
    ]
    assert "basis" not in ask("stockouts", role="operations").json()
