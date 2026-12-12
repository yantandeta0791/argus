from fastapi.testclient import TestClient

from argus.cortex.workspace import build


def config():
    base = dict(kind="sample", domain="accounts", audience=["sales"])
    return {
        "sources": {
            "Accounts": base,
            "Notes": dict(base, installed_by_default=False),
            "Private": dict(base, audience=["finance"], credential_env="HIDDEN"),
        }
    }


def set_app(c, app, installed=True):
    return c.put("/store/apps", json={"id": app, "installed": installed})


def review(c, *names, skill=None):
    return c.post("/ask", json={"term": "Northwind", "sources": names, "skill": skill})


def test_installation_controls_actual_reviews_and_survives_restart(tmp_path):
    db = tmp_path / "library.db"
    with TestClient(build(config(), library=db)) as c:
        catalog = c.get("/store/apps")
        assert (
            catalog.status_code == 200
            and "Private" not in catalog.text
            and "HIDDEN" not in catalog.text
        )
        assert set_app(c, "connector:Private").status_code == 404
        assert review(c, "Notes").status_code == 403
        assert set_app(c, "connector:Notes").is_success
        assert review(c, "Notes").is_success
    with TestClient(build(config(), library=db)) as c:
        assert c.get("/capabilities").json()["sources"] == ["Accounts", "Notes"]
        assert set_app(c, "connector:Notes", False).is_success
        assert review(c, "Notes").status_code == 403


def test_skill_cannot_change_scope_and_loses_access_with_dependency(tmp_path):
    cfg = config()
    brief = dict(
        owner="Sales",
        description="Account summary",
        instruction="List next steps",
        sources=["Accounts", "Notes"],
        audience=["sales"],
    )
    cfg["skills"] = {"Brief": brief, "Sensitive": dict(brief, sources=["Private"])}
    stop = tmp_path / "stop"
    with TestClient(build(cfg)) as c:
        assert "Brief" not in c.get("/store/apps").text
    cfg["combinations"] = {"sales": [["Accounts", "Notes"]]}
    with TestClient(build(cfg, withdraw=stop)) as c:
        apps = c.get("/store/apps").text
        assert "Brief" in apps and "Sensitive" not in apps
        assert set_app(c, "skill:Brief").status_code == 409
        assert set_app(c, "connector:Notes").is_success
        assert review(c, "Accounts", "Notes", skill="Brief").status_code == 403
        assert set_app(c, "skill:Brief").is_success
        assert review(c, "Accounts", skill="Brief").status_code == 403
        assert (
            review(c, "Accounts", "Notes", skill="Brief").json()["instruction"]
            == "List next steps"
        )
        assert set_app(c, "connector:Notes", False).is_success
        assert review(c, "Accounts", "Notes", skill="Brief").status_code == 403
        assert set_app(c, "skill:Brief", False).is_success
        stop.touch()
        assert c.get("/store/apps").status_code == 503
        assert set_app(c, "connector:Notes").status_code == 503


def test_store_and_research_share_one_shell():
    with TestClient(build(config())) as c:
        store = c.get("/store")
        assert (
            store.is_success
            and "App store" in store.text
            and c.get("/").text == store.text
        )
        assert (
            c.put(
                "/store/apps",
                json={"id": "connector:Notes", "installed": True, "endpoint": "other"},
            ).status_code
            == 422
        )


def test_hidden_live_integration_cannot_change_visible_workspace():
    cfg = config()
    cfg["sources"]["Private"].update(kind="jira", endpoint="https://example.invalid")
    with TestClient(build(cfg)) as c:
        assert c.get("/capabilities").json()["mode"] == "SYNTHETIC"
