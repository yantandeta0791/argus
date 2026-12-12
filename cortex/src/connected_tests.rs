use super::*;
use axum::body::{Body, to_bytes};
use chrono::Utc;
use jsonwebtoken::{Algorithm, EncodingKey, Header, encode, jwk::Jwk};
use rsa::pkcs1::EncodeRsaPrivateKey;
use tower::ServiceExt;
async fn call(
    app: &Router,
    method: &str,
    path: &str,
    token: &str,
    body: Value,
    status: u16,
) -> Value {
    let req = Request::builder()
        .method(method)
        .uri(path)
        .header("host", "localhost")
        .header("authorization", format!("Bearer {token}"))
        .header("content-type", "application/json")
        .body(Body::from(body.to_string()))
        .unwrap();
    let r = app.clone().oneshot(req).await.unwrap();
    assert_eq!(r.status(), status, "{path}");
    serde_json::from_slice(&to_bytes(r.into_body(), 2000000).await.unwrap()).unwrap()
}

#[tokio::test]
async fn delegated_access_separates_identities() {
    let mut net = http::Network::new().unwrap();
    let rsa = rsa::RsaPrivateKey::new(&mut rand::thread_rng(), 2048).unwrap();
    let key = EncodingKey::from_rsa_der(rsa.to_pkcs1_der().unwrap().as_bytes());
    let mut header = Header::new(Algorithm::RS256);
    header.kid = Some("test".into());
    let mut public = Jwk::from_encoding_key(&key, Algorithm::RS256).unwrap();
    public.common.key_id = header.kid.clone();
    net.handler = Some(Arc::new(move |req| {
        assert_eq!(
            req.url().as_str(),
            "https://login.microsoftonline.com/org/discovery/v2.0/keys"
        );
        let out = json!({"keys":[public]});
        Box::pin(async move { Some(out) })
    }));
    let cfg = r#"
 [entra]
 tenant="org"
 client="app"
 audience="api"
 [entra.users.one]
 role="sales"
 admin=true
 [entra.users.two]
 role="sales"
 admin=true
 [sources.sales]
 kind="sample"
 domain="sales"
 audience=["sales"]
 [sources.work]
 kind="jira"
 domain="sales"
 audience=["sales"]
 credential_env="OPERATOR"
 endpoint="https://example.invalid"
 [sources.extra]
 kind="sample"
 domain="sales"
 audience=["sales"]
 approval_required=true
 "#;
    let app = build(cfg, ":memory:", "hold".into(), true, net).unwrap();
    let now = Utc::now().timestamp();
    let token = |oid: &str, client: &str| {
        encode(
            &header,
            &json!({
                "iat": now,
                "exp": now+120,
                "nbf": now,
                "oid": oid,
                "tid": "org",
                "iss": "https://login.microsoftonline.com/org/v2.0",
                "scp": "Cortex.Read",
                "aud": "api",
                "azp": client
            }),
            &key,
        )
        .unwrap()
    };
    let a = token("one", "app");
    let b = token("two", "app");
    assert_eq!(
        call(&app, "GET", "/capabilities", &a, Value::Null, 200).await["sources"],
        json!(["sales"])
    );
    call(
        &app,
        "PUT",
        "/store/apps",
        &a,
        json!({"id":"connector:sales","installed":false}),
        200,
    )
    .await;
    let q = json!({"term":"Northwind","sources":["sales"]});
    call(&app, "POST", "/ask", &a, q.clone(), 403).await;
    call(&app, "POST", "/ask", &b, q, 200).await;
    call(
        &app,
        "GET",
        "/desk",
        &token("one", "other"),
        Value::Null,
        401,
    )
    .await;
    call(
        &app,
        "GET",
        "/desk",
        &token("missing", "app"),
        Value::Null,
        403,
    )
    .await;
    let id = call(
        &app,
        "POST",
        "/requests",
        &a,
        json!({"source":"extra","reason":"Review"}),
        200,
    )
    .await;
    let decision = json!({"id":id["id"],"approve":true});
    call(&app, "POST", "/admin/decision", &a, decision.clone(), 403).await;
    call(&app, "POST", "/admin/decision", &b, decision, 200).await;
    assert!(
        workspace(
            &format!("scheduler=true\n{cfg}"),
            ":memory:",
            "hold".into(),
            true
        )
        .is_err()
    );
}

#[tokio::test]
async fn registered_connector_requests_and_responses() {
    for (kind, path, reply) in [
        (
            "jira",
            "/rest/api/3/search/jql",
            json!({"issues":[{"key":"4","fields":{"summary":"Northwind"}}]}),
        ),
        (
            "outlook",
            "/v1.0/me/messages",
            json!({"value":[{"id":"4","subject":"Northwind"}]}),
        ),
        (
            "confluence",
            "/wiki/rest/api/content/search",
            json!({"results":[{"id":"4","title":"Northwind"}]}),
        ),
        (
            "salesforce",
            "/services/data/v60.0/query",
            json!({"records":[{"Id":"4","Name":"Northwind"}]}),
        ),
        (
            "dynamics",
            "/api/data/v9.2/accounts",
            json!({"value":[{"accountid":"4","name":"Northwind"}]}),
        ),
        (
            "plugin",
            "/v1/search",
            json!({"items":[{"id":"4","title":"Northwind"}]}),
        ),
        (
            "databricks",
            "/api/2.0/sql/statements",
            json!({
                "status": {"state":"SUCCEEDED"},
                "manifest": {"total_chunk_count":1,"total_row_count":1},
                "result": {"data_array":[[4,"Northwind"]]}
            }),
        ),
        (
            "powerbi",
            "/v1.0/myorg/datasets/test/executeQueries",
            json!({"results":[{"tables":[{"rows":[{"[id]":"4","[title]":"Northwind"},{"[id]":"5","[title]":"Other"}]}]}]}),
        ),
    ] {
        let cfg = format!(
            r#"[sources.source]
kind="{kind}"
domain="test"
audience=["sales"]
endpoint="https://example.invalid"
credential_env="VENDOR"
warehouse="test"
dataset="test"
statement="{}"
"#,
            if kind == "powerbi" {
                "EVALUATE 'Approved'"
            } else {
                "SELECT id,title FROM approved WHERE account=:term"
            }
        );
        let mut net = http::Network::new().unwrap();
        net.secret = |n| (n == "VENDOR").then(|| "fixture".into());
        net.handler = Some(Arc::new(move |r| {
            assert_eq!(r.url().path(), path);
            assert_eq!(r.headers()["authorization"], "Bearer fixture");
            if ["databricks", "powerbi"].contains(&kind) {
                assert_eq!(r.method(), "POST");
                let body: Value =
                    serde_json::from_slice(r.body().unwrap().as_bytes().unwrap()).unwrap();
                if kind == "powerbi" {
                    assert_eq!(body["queries"][0]["query"], "EVALUATE 'Approved'")
                } else {
                    assert_eq!(body["parameters"][0]["value"], "Northwind");
                    assert_eq!(
                        body["statement"],
                        "SELECT id,title FROM approved WHERE account=:term"
                    )
                }
            } else {
                assert_eq!(r.method(), "GET");
                assert!(r.url().as_str().contains("Northwind"))
            }
            let reply = reply.clone();
            Box::pin(async move { Some(reply) })
        }));
        let app = build(&cfg, ":memory:", "hold".into(), false, net).unwrap();
        let response = call(
            &app,
            "POST",
            "/ask",
            "",
            json!({"term":"Northwind","sources":["source"]}),
            200,
        )
        .await;
        assert_eq!(
            response["evidence"],
            json!([{"source":"source","id":"4","title":"Northwind"}])
        );
    }
}

#[tokio::test]
async fn inference_only_uses_authorized_complete_evidence() {
    for provider in ["local", "azure"] {
        let cfg = format!(
            r#"operator_admin=true
[model]
provider="{provider}"
model="demo"
resource="sandbox"
[combinations]
sales=[["live","blocked"]]
[sources.live]
kind="sample"
domain="sales"
audience=["sales"]
inference=["local","azure"]
[sources.blocked]
kind="jira"
domain="sales"
audience=["sales"]
inference=["local","azure"]
endpoint="https://example.invalid"
credential_env="ABSENT"
"#
        );
        let mut net = http::Network::new().unwrap();
        let calls = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let n = calls.clone();
        net.secret = |n| (n == "CORTEX_AZURE_TOKEN").then(|| "fixture".into());
        net.handler = Some(Arc::new(move |r| {
            if provider == "local" {
                assert_eq!(
                    r.url().as_str(),
                    "http://127.0.0.1:11434/v1/chat/completions"
                );
                assert!(!r.headers().contains_key("authorization"))
            } else {
                assert_eq!(
                    r.url().as_str(),
                    "https://sandbox.openai.azure.com/openai/v1/chat/completions"
                );
                assert_eq!(r.headers()["authorization"], "Bearer fixture")
            }
            let i = n.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            Box::pin(async move {
                Some(
                    json!({"choices":[{"message":{"content":if i==0{"Answer [1]"}else{"Unknown [2]"}}}]}),
                )
            })
        }));
        let app = build(&cfg, ":memory:", "hold".into(), false, net).unwrap();
        let ask = |sources: Value| {
            call(
                &app,
                "POST",
                "/ask",
                "",
                json!({"term":"Northwind","sources":sources}),
                200,
            )
        };
        assert_eq!(ask(json!(["live"])).await["summary"], "Answer [1]");
        assert!(ask(json!(["live"])).await["summary"].is_null());
        let partial = ask(json!(["live", "blocked"])).await;
        assert_eq!(partial["unavailable"], json!(["blocked"]));
        assert!(partial["summary"].is_null());
        call(
            &app,
            "POST",
            "/admin/model",
            "",
            json!({"domain":"sales","provider":"off"}),
            200,
        )
        .await;
        assert!(ask(json!(["live"])).await["summary"].is_null());
        assert_eq!(calls.load(std::sync::atomic::Ordering::SeqCst), 2);
    }
}

#[tokio::test]
async fn withdrawal_while_retrieving_suppresses_response() {
    let dir = tempfile::tempdir().unwrap();
    let marker = dir.path().join("hold");
    let cfg = r#"[sources.s]
kind="plugin"
domain="Sales"
audience=["sales"]
credential_env="DEMO"
endpoint="https://example.invalid"
"#;
    let mut net = http::Network::new().unwrap();
    net.secret = |_| Some("synthetic".into());
    let hold = marker.clone();
    net.handler = Some(Arc::new(move |_| {
        std::fs::write(&hold, "").unwrap();
        Box::pin(async { Some(json!({"items":[{"title":"Northwind","id":"1"}]})) })
    }));
    let app = build(cfg, ":memory:", marker, false, net).unwrap();
    let r = call(
        &app,
        "POST",
        "/ask",
        "",
        json!({"term":"Northwind","sources":["s"]}),
        503,
    )
    .await;
    assert!(r.get("evidence").is_none());
}

#[tokio::test]
async fn separate_sites_overlap_with_independent_credentials() {
    let cfg = r#"
 [combinations]
 sales=[["east","west"]]
 [sources.east]
 kind="jira"
 endpoint="https://east.example.invalid"
 credential_env="EAST"
 audience=["sales"]
 domain="sales"
 timeout=1
 [sources.west]
 kind="jira"
 endpoint="https://west.example.invalid"
 credential_env="WEST"
 audience=["sales"]
 domain="sales"
 timeout=1
 "#;
    let mut net = http::Network::new().unwrap();
    net.secret = |key| Some(key.to_lowercase());
    let barrier = Arc::new(tokio::sync::Barrier::new(2));
    net.handler = Some(Arc::new(move |r| {
        let site = r
            .url()
            .host_str()
            .unwrap()
            .split('.')
            .next()
            .unwrap()
            .to_owned();
        assert_eq!(r.headers()["authorization"], format!("Bearer {site}"));
        let barrier = barrier.clone();
        Box::pin(async move {
            barrier.wait().await;
            Some(json!({"issues":[{"key":"R","fields":{"summary":site}}]}))
        })
    }));
    let app = build(cfg, ":memory:", "hold".into(), false, net).unwrap();
    let result = call(
        &app,
        "POST",
        "/ask",
        "",
        json!({"term":"Northwind","sources":["east","west"]}),
        200,
    )
    .await;
    assert_eq!(result["evidence"][0]["title"], "east");
    assert_eq!(result["evidence"][1]["title"], "west");
}

#[tokio::test]
async fn failed_reads_surface_in_agent_history() {
    let cfg = r#"[sources.vendor]
 kind="plugin"
 endpoint="https://service.example.invalid"
 credential_env="UPSTREAM"
 audience=["sales"]
 domain="sales"
 timeout=0.02"#;
    for timeout in [true, false] {
        let mut net = http::Network::new().unwrap();
        net.secret = |_| Some("fixture".into());
        net.handler = Some(Arc::new(move |_| {
            Box::pin(async move {
                if timeout {
                    tokio::time::sleep(std::time::Duration::from_millis(200)).await
                }
                Some(json!({"items":[{"title":null,"id":1}]}))
            })
        }));
        let app = build(cfg, ":memory:", "hold".into(), false, net).unwrap();
        let agent = call(
            &app,
            "POST",
            "/agents",
            "",
            json!({"name":"Check","query":{"term":"Northwind","sources":["vendor"]}}),
            200,
        )
        .await;
        let path = format!("/agents/{}/run", agent["id"].as_str().unwrap());
        call(&app, "POST", &path, "", json!({}), 503).await;
        let desk = call(&app, "GET", "/desk", "", Value::Null, 200).await;
        assert_eq!(desk["runs"][0]["status"], "Failed");
        assert_eq!(desk["history"], json!([]));
    }
}
