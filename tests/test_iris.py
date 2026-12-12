import pytest
from fastapi.testclient import TestClient

from argus.cortex.workspace import build


def config():
    return {
        "sources": {
            "orders": dict(
                kind="sample",
                domain="Sales",
                audience=["sales"],
                titles=["Northwind · renewal"],
            ),
            "hidden": dict(
                kind="sample", domain="HR", audience=["hr"], titles=["Private payroll"]
            ),
        },
        "knowledge": {
            "Renewal": dict(
                source="orders",
                kind="Guide",
                owner="Sales",
                body="Review quarterly invoices.",
            ),
            "Secret": dict(
                source="hidden", kind="Metric", owner="HR", body="Private payroll"
            ),
        },
    }


def test_save_search_project_restart_withdraw(tmp_path):
    db = tmp_path / "iris.db"
    stop = tmp_path / "withdrawn"
    with TestClient(build(config(), library=db, withdraw=stop)) as c:
        assert len(c.get("/knowledge?q=invoice").json()) == 1
        assert not c.get("/knowledge?q=payroll").json()
        assert (
            c.post("/projects", json={"name": "Bad", "files": ["Secret"]}).status_code
            == 403
        )
        assert c.post("/projects", json={"name": "Q4", "files": ["Renewal"]}).is_success
    with TestClient(build(config(), library=db, withdraw=stop)) as c:
        assert c.get("/desk").json()["projects"][0]["files"] == ["Renewal"]
        c.put("/store/apps", json={"id": "connector:orders", "installed": False})
        assert c.get("/desk").json()["projects"][0]["files"] == []
        assert not c.get("/knowledge").json()
        stop.touch()
        assert c.get("/desk").status_code == 503


def test_history_and_agent_recheck_installation():
    with TestClient(build(config())) as c:
        query = dict(term="Northwind", sources=["orders"])
        chat = c.post("/conversations", json=query).json()
        assert chat["evidence"][0]["source"] == "orders"
        agent = c.post(
            "/agents", json=dict(name="Daily", query=query, cadence="Manual")
        ).json()
        assert c.post("/agents/" + agent["id"] + "/run").json()["evidence"]
        assert c.put("/pins", json={"app": "connector:orders", "pin": True}).is_success
        state = c.get("/desk").json()
        assert len(state["history"]) == 2 and state["runs"][0]["count"] == 1
        assert "Northwind · renewal" not in str(state)
        assert state["pins"] == ["connector:orders"]
        c.put("/store/apps", json={"id": "connector:orders", "installed": False})
        assert c.post("/agents/" + agent["id"] + "/run").status_code == 403
        assert not c.get("/desk").json()["history"]
        assert not c.get("/desk").json()["agents"]


def test_real_review_and_domain_policy(tmp_path):
    db = tmp_path / "workflow.db"
    cfg = config()
    cfg["sources"]["orders"]["approval_required"] = True
    with TestClient(build(cfg, library=db)) as c:
        assert c.get("/admin").status_code == 403
        assert c.get("/capabilities").json()["sources"] == []
        rid = c.post(
            "/requests", json={"source": "orders", "reason": "Weekly report"}
        ).json()["id"]
        assert (
            c.post("/admin/decision", json={"id": rid, "approve": True}).status_code
            == 403
        )
    with TestClient(build(dict(cfg, operator_admin=True), library=db)) as c:
        assert c.get("/admin").json()["requests"][0]["id"] == rid
        assert c.post("/admin/decision", json={"id": rid, "approve": True}).is_success
        assert (
            c.post("/admin/decision", json={"id": rid, "approve": True}).status_code
            == 409
        )
        assert (
            c.post(
                "/admin/model", json={"domain": "Sales", "provider": "azure"}
            ).status_code
            == 403
        )
        assert c.post(
            "/admin/model", json={"domain": "Sales", "provider": "off"}
        ).is_success
        assert len(c.get("/admin").json()["activity"]) == 2
        assert c.get("/capabilities").json()["sources"] == ["orders"]
        assert (
            c.post("/requests", json={"source": "hidden", "reason": "test"}).status_code
            == 403
        )


def test_scheduler_is_opt_in_and_reports_real_run():
    agent = dict(
        name="Review",
        query=dict(term="Northwind", sources=["orders"]),
        active=True,
        cadence="Every weekday",
    )
    with TestClient(build(config())) as c:
        assert c.post("/agents", json=agent).status_code == 403
    with TestClient(build(dict(config(), scheduler=True))) as c:
        assert c.post("/agents", json=agent).is_success
        assert c.get("/desk").json()["scheduler"]

        from datetime import datetime

        for _ in range(2):
            c.portal.call(c.app.state.scheduled, datetime(2099, 1, 5, 9))
        assert len(c.get("/desk").json()["runs"]) == 1


def test_iris_assets():
    with TestClient(build(config())) as c:
        assert "/ui/client.js" in c.get("/iris").text
        for path in ("client.js", "design.js", "iris.css"):
            assert c.get("/ui/" + path).is_success
        assert c.get("/ui/workspace.py").status_code == 404


def test_governance_denies_model_and_isolates_principals(monkeypatch):
    import threading

    import httpx

    from argus.cortex import workspace
    from argus.cortex.identity import User

    sent = threading.Event()

    def provider(request):
        sent.set()
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Renewal [1]"}}]}
        )

    monkeypatch.setattr(
        workspace,
        "verifier",
        lambda _: (
            lambda header: User(
                role="sales", principal=header, admin=header == "reviewer"
            )
        ),
    )
    cfg = dict(
        config(),
        model={"provider": "local", "model": "test"},
        entra={"tenant": "tenant", "audience": "a", "client": "c", "users": {}},
    )
    cfg["sources"]["orders"].update(approval_required=True, inference=["local"])
    with TestClient(build(cfg, transport=httpx.MockTransport(provider))) as c:
        who = {"Authorization": "reviewer"}
        rid = c.post(
            "/requests", headers=who, json=dict(source="orders", reason="Test")
        ).json()["id"]
        assert (
            c.post(
                "/admin/decision", headers=who, json=dict(id=rid, approve=True)
            ).status_code
            == 403
        )
        q = dict(term="Northwind", sources=["orders"])
        employee = {"Authorization": "analyst"}
        rid = c.post(
            "/requests", headers=employee, json=dict(source="orders", reason="Review")
        ).json()["id"]
        assert c.post(
            "/admin/decision", headers=who, json=dict(id=rid, approve=True)
        ).is_success
        assert c.post("/conversations", headers=employee, json=q).is_success
        assert sent.is_set()
        assert not c.get("/desk", headers=who).json()["history"]
        sent.clear()
        assert c.post(
            "/admin/model", headers=who, json=dict(domain="Sales", provider="off")
        ).is_success
        assert c.post("/ask", headers=employee, json=q).json()["summary"] is None
        assert not sent.is_set()
    with pytest.raises(ValueError):
        build(dict(cfg, scheduler=True))


def test_demo_domains():
    import tomllib
    from pathlib import Path

    with TestClient(build(tomllib.loads(Path("docs/iris.toml").read_text()))) as c:
        assert len({k["domain"] for k in c.get("/knowledge").json()}) >= 12
        for s in c.get("/capabilities").json()["sources"]:
            assert c.post("/ask", json=dict(term="Northwind", sources=[s])).json()[
                "evidence"
            ]


def test_uninstall_clears_pin():
    with TestClient(build(config())) as c:
        c.put("/pins", json={"app": "connector:orders", "pin": True})
        for installed in (False, True):
            c.put(
                "/store/apps", json={"id": "connector:orders", "installed": installed}
            )
        assert not c.get("/desk").json()["pins"]


def test_revoke_grant_hides_saved_data():
    cfg = dict(config(), operator_admin=True)
    cfg["sources"]["orders"]["approval_required"] = True
    with TestClient(build(cfg)) as c:
        grant = c.post("/requests", json={"source": "orders", "reason": "test"}).json()[
            "id"
        ]
        c.post("/admin/decision", json=dict(id=grant, approve=True)).raise_for_status()
        query = dict(term="Northwind", sources=["orders"])
        assert c.post("/conversations", json=query).is_success
        assert c.get("/admin").json()["grants"][0]["id"] == grant
        assert c.post("/admin/revoke", json=dict(id=grant)).is_success
        assert c.post("/admin/revoke", json=dict(id=grant)).status_code == 409
        assert c.post("/ask", json=query).status_code == 403
        assert not c.get("/desk").json()["history"]
        assert not c.get("/knowledge").json()


def test_failed_agent_runs_have_visible_status(monkeypatch):
    monkeypatch.delenv("IRIS_TEST_MISSING", raising=False)
    cfg = config()
    cfg["sources"]["orders"].update(
        kind="plugin",
        endpoint="https://fixture.invalid",
        credential_env="IRIS_TEST_MISSING",
    )
    with TestClient(build(cfg)) as c:
        a = c.post(
            "/agents",
            json=dict(name="Offline", query=dict(term="Test", sources=["orders"])),
        ).json()
        assert c.post("/agents/" + a["id"] + "/run").status_code == 503
        assert c.get("/desk").json()["runs"][0]["status"] == "Failed"
