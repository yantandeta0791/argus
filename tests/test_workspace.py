import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from argus.cortex.workspace import build


def fixture(kind="sample", **options):
    return {"kind": kind, "audience": ["sales"], "domain": "sales", **options}


def request(client, sources=("sales",), **extra):
    return client.post(
        "/ask", json=dict(term="Northwind", sources=list(sources), **extra)
    )


def test_offline_search_with_evidence():
    with TestClient(build({"sources": {"sales": fixture()}})) as c:
        data = request(c).json()
        assert data["evidence"][0]["title"] == "Northwind · Renewal review"
        assert data["evidence"][0]["source"] == "sales"
        assert data["provider"] == "off"
        assert request(c, role="admin").status_code == 422


def test_restricted_combination_and_withdrawal(tmp_path):
    stop = tmp_path / "hold"
    cfg = {
        "sources": {
            "sales": fixture(),
            "people": fixture(domain="hr"),
            "pay": fixture(audience=["hr"]),
        }
    }
    with TestClient(build(cfg, withdraw=stop)) as c:
        assert request(c, ["sales", "people"]).status_code == 403
        assert request(c, ["pay"]).status_code == 403
        assert "pay" not in c.get("/capabilities").text
        stop.touch()
        assert request(c).status_code == 503


def test_local_provider_is_confined_and_cited():
    def llm(req):
        assert str(req.url) == "http://127.0.0.1:11434/v1/chat/completions"
        assert "authorization" not in req.headers
        assert json.loads(req.content)["model"] == "local-review"
        return httpx.Response(200, json={"choices": [{"message": {"content": result}}]})

    cfg = {
        "sources": {"sales": fixture(inference=["local"])},
        "model": {"provider": "local", "model": "local-review"},
    }
    with TestClient(build(cfg, transport=httpx.MockTransport(llm))) as c:
        result = "Review the renewal [1]"
        assert request(c).json()["summary"] == result
        result = "Review [2]"
        assert request(c).json()["summary"] is None
    with pytest.raises(ValueError):
        build(dict(cfg, model=dict(cfg["model"], url="https://example.org")))


def test_two_independent_jira_sites_overlap(monkeypatch):
    active = set()

    async def vendor(req):
        assert req.url.path == "/rest/api/3/search/jql"
        assert req.headers["authorization"] == "Bearer " + req.url.host.split(".")[0]
        active.add(req.url.host)
        await asyncio.sleep(0.025)
        assert len(active) == 2
        return httpx.Response(
            200, json={"issues": [{"key": "A-1", "fields": {"summary": req.url.host}}]}
        )

    cfg = {"sources": {}, "combinations": {"sales": [["east", "west"]]}}
    for name in ("east", "west"):
        monkeypatch.setenv(name.upper(), name)
        cfg["sources"][name] = fixture(
            "jira",
            endpoint=f"https://{name}.atlassian.net",
            credential_env=name.upper(),
        )
    with TestClient(build(cfg, transport=httpx.MockTransport(vendor))) as c:
        result = request(c, ["east", "west"]).json()
        assert [x["title"] for x in result["evidence"]] == [
            "east.atlassian.net",
            "west.atlassian.net",
        ]


@pytest.mark.parametrize(
    "kind,path,body",
    [
        (
            "outlook",
            "/v1.0/me/messages",
            {"value": [{"id": "4", "subject": "Northwind"}]},
        ),
        (
            "confluence",
            "/wiki/rest/api/content/search",
            {"results": [{"id": "4", "title": "Northwind"}]},
        ),
        (
            "salesforce",
            "/services/data/v60.0/query",
            {"records": [{"Id": "4", "Name": "Northwind"}]},
        ),
        (
            "dynamics",
            "/api/data/v9.2/accounts",
            {"value": [{"accountid": "4", "name": "Northwind"}]},
        ),
        ("plugin", "/v1/search", {"items": [{"id": "4", "title": "Northwind"}]}),
    ],
)
def test_search_contract(kind, path, body, monkeypatch):
    monkeypatch.setenv("ACCESS", "fixture")

    def vendor(req):
        assert req.url.path == path and "Northwind" in str(req.url)
        assert req.method == "GET"
        return httpx.Response(200, json=body)

    cfg = {
        "sources": {
            "sales": fixture(
                kind, endpoint="https://vendor.example", credential_env="ACCESS"
            )
        }
    }
    with TestClient(build(cfg, transport=httpx.MockTransport(vendor))) as c:
        assert request(c).json()["evidence"] == [
            {"source": "sales", "id": "4", "title": "Northwind"}
        ]


def test_shared_mode_requires_a_verified_principal():
    cfg = {
        "sources": {"sales": fixture()},
        "entra": {
            "tenant": "org",
            "client": "app",
            "audience": "api",
            "users": {"one": {"role": "sales"}},
        },
    }
    with TestClient(build(cfg)) as c:
        assert request(c).status_code == 401
        assert (
            c.get(
                "/capabilities", headers={"authorization": "Bearer invalid"}
            ).status_code
            == 401
        )


def test_delegated_identity_never_uses_operator_credentials(monkeypatch):
    import time
    from types import SimpleNamespace

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *args: SimpleNamespace(key=key.public_key()),
    )
    now = int(time.time())
    claims = dict(
        iss="https://login.microsoftonline.com/org/v2.0",
        tid="org",
        aud="api",
        azp="app",
        scp="Cortex.Read",
        oid="one",
        exp=now + 100,
        iat=now,
        nbf=now,
    )
    cfg = {
        "sources": {
            "sales": fixture(),
            "work": fixture(
                "jira", endpoint="https://test.invalid", credential_env="OPERATOR"
            ),
        },
        "entra": {
            "tenant": "org",
            "client": "app",
            "audience": "api",
            "users": {"one": {"role": "sales"}, "two": {"role": "sales"}},
        },
    }
    with TestClient(build(cfg)) as c:
        c.headers["Authorization"] = "Bearer " + jwt.encode(
            claims, key, algorithm="RS256"
        )
        assert c.get("/capabilities").json()["sources"] == ["sales"]
        assert request(c, ["work"]).status_code == 403
        assert "work" not in c.get("/store/apps").text
        original = c.headers["Authorization"]
        assert c.put(
            "/store/apps", json={"id": "connector:sales", "installed": False}
        ).is_success
        assert request(c).status_code == 403
        c.headers["Authorization"] = "Bearer " + jwt.encode(
            dict(claims, oid="two"), key, algorithm="RS256"
        )
        assert request(c).is_success
        c.headers["Authorization"] = original
        assert request(c).status_code == 403
        c.headers["Authorization"] = "Bearer " + jwt.encode(
            dict(claims, azp="other"), key, algorithm="RS256"
        )
        assert request(c).status_code == 401


def test_browser_has_source_selector():
    with TestClient(build({"sources": {"sales": fixture()}})) as c:
        assert "Cortex" in c.get("/").text


def test_no_inference_after_revocation_or_partial_failure(monkeypatch, tmp_path):
    withdrawn = tmp_path / "stop"
    monkeypatch.setenv("TOKEN", "test")
    calls = []

    def simulate(req):
        calls.append(req.url.host)
        if len(calls) == 2:
            withdrawn.touch()
        return httpx.Response(429)

    cfg = {
        "model": {"provider": "local", "model": "test"},
        "sources": {
            "sales": fixture(inference=["local"]),
            "remote": fixture(
                "plugin",
                endpoint="https://search.example",
                credential_env="TOKEN",
                inference=["local"],
            ),
        },
        "combinations": {"sales": [["sales", "remote"]]},
    }
    with TestClient(
        build(cfg, transport=httpx.MockTransport(simulate), withdraw=withdrawn)
    ) as c:
        assert request(c, ["sales", "remote"]).json()["unavailable"] == ["remote"]
        assert request(c, ["sales", "remote"]).status_code == 503
        assert calls == ["search.example"] * 2


def test_container_rejects_missing_identity():
    from argus.cortex.serve import application

    with pytest.raises(ValueError):
        application(
            "role='sales'\n[sources.sales]\nkind='sample'\ndomain='retail'\naudience=['sales']",
            shared=True,
        )


@pytest.mark.parametrize("kind", ["powerbi", "databricks"])
def test_registered_query(kind, monkeypatch):
    monkeypatch.setenv("DELEGATED", "sample")

    def vendor(req):
        payload = json.loads(req.content)
        assert req.method == "POST"
        if kind == "powerbi":
            assert payload["queries"][0]["query"] == "EVALUATE 'Approved'"
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "tables": [
                                {"rows": [{"[id]": "1", "[title]": "Northwind review"}]}
                            ]
                        }
                    ]
                },
            )
        assert (
            payload["statement"] == "SELECT id,title FROM approved WHERE account=:term"
        )
        assert payload["parameters"][0]["value"] == "Northwind"
        return httpx.Response(
            200,
            json={
                "status": {"state": "SUCCEEDED"},
                "manifest": {"total_chunk_count": 1, "total_row_count": 1},
                "result": {"data_array": [["1", "Northwind review"]]},
            },
        )

    attrs = (
        {"statement": "EVALUATE 'Approved'", "dataset": "test"}
        if kind == "powerbi"
        else {
            "statement": "SELECT id,title FROM approved WHERE account=:term",
            "warehouse": "test",
        }
    )
    cfg = {
        "sources": {
            "sales": fixture(
                kind,
                endpoint="https://vendor.example",
                credential_env="DELEGATED",
                **attrs,
            )
        }
    }
    with TestClient(build(cfg, transport=httpx.MockTransport(vendor))) as c:
        assert request(c).json()["evidence"][0]["title"] == "Northwind review"
