use axum::{
    Router,
    body::{Body, to_bytes},
    http::Request,
};
use serde_json::{Value, json};
use tower::ServiceExt;
async fn request(app: &Router, method: &str, path: &str, payload: Value, status: u16) -> Value {
    let req = Request::builder()
        .method(method)
        .uri(path)
        .header("host", "localhost")
        .header("content-type", "application/json")
        .body(Body::from(payload.to_string()))
        .unwrap();
    let res = app.clone().oneshot(req).await.unwrap();
    assert_eq!(res.status(), status, "{method} {path}");
    assert!(res.headers().contains_key("x-decision-id"));
    let data = to_bytes(res.into_body(), 2000000).await.unwrap();
    serde_json::from_slice(&data).unwrap()
}
#[tokio::test]
async fn catalog_respects_grants() {
    let app = cortex::workspace(
        include_str!("../../docs/iris.toml"),
        ":memory:",
        "withdrawn".into(),
        false,
    )
    .unwrap();
    let c = request(&app, "GET", "/capabilities", Value::Null, 200).await;
    assert_eq!(c["sources"].as_array().unwrap().len(), 14);
    assert_eq!(c["suggested"], json!(["Sales", "Support", "Operations"]));
    assert_eq!(c["mode"], "SYNTHETIC");
}

const DEMO: &str = include_str!("../../docs/iris.toml");
fn pilot() -> Router {
    cortex::workspace(DEMO, ":memory:", "hold".into(), false).unwrap()
}
#[tokio::test]
async fn search_and_installation_survive_restart() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("db");
    let hold = dir.path().join("hold");
    let build = || cortex::workspace(DEMO, path.to_str().unwrap(), hold.clone(), false).unwrap();
    let app = build();
    let asset = request(&app, "GET", "/knowledge?q=invoice", Value::Null, 200).await;
    assert_eq!(asset[0]["name"], "Net sales");
    let p = request(
        &app,
        "POST",
        "/projects",
        json!({"name":"Review","files":["Net sales"]}),
        200,
    )
    .await;
    assert!(p["id"].is_string());
    request(
        &app,
        "POST",
        "/projects",
        json!({"name":"Bad","files":["Unregistered"]}),
        403,
    )
    .await;
    request(
        &app,
        "PUT",
        "/pins",
        json!({"app":"connector:Finance summary","pin":true}),
        200,
    )
    .await;
    drop(app);
    let app = build();
    let desk = request(&app, "GET", "/desk", Value::Null, 200).await;
    assert_eq!(desk["projects"][0]["files"][0], "Net sales");
    assert_eq!(desk["pins"][0], "connector:Finance summary");
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"connector:Finance summary","installed":false}),
        200,
    )
    .await;
    let desk = request(&app, "GET", "/desk", Value::Null, 200).await;
    assert_eq!(desk["projects"][0]["files"], json!([]));
    assert_eq!(desk["pins"], json!([]));
    std::fs::write(hold, "").unwrap();
    request(&app, "GET", "/desk", Value::Null, 503).await;
}

#[tokio::test]
async fn approval_rechecks_and_audits() {
    let app = pilot();
    let source = "Contract summaries";
    let req = json!({"source":source,"reason":"Pilot"});
    let grant = request(&app, "POST", "/requests", req.clone(), 200).await;
    request(&app, "POST", "/requests", req, 409).await;
    let decision = json!({"id":grant["id"],"approve":true});
    request(&app, "POST", "/admin/decision", decision.clone(), 200).await;
    request(&app, "POST", "/admin/decision", decision, 409).await;
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"connector:Contract summaries","installed":true}),
        200,
    )
    .await;
    request(
        &app,
        "POST",
        "/admin/revoke",
        json!({"id":grant["id"]}),
        200,
    )
    .await;
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"connector:Contract summaries","installed":true}),
        409,
    )
    .await;
    request(
        &app,
        "POST",
        "/admin/model",
        json!({"domain":"Sales","provider":"azure"}),
        403,
    )
    .await;
    request(
        &app,
        "POST",
        "/admin/model",
        json!({"domain":"Sales","provider":"off"}),
        200,
    )
    .await;
    let admin = request(&app, "GET", "/admin", Value::Null, 200).await;
    assert_eq!(admin["activity"].as_array().unwrap().len(), 3);
    assert_eq!(admin["grants"], json!([]));
    let ordinary = cortex::workspace(
        include_str!("../../docs/workspace.toml"),
        ":memory:",
        "hold".into(),
        false,
    )
    .unwrap();
    request(&ordinary, "GET", "/admin", Value::Null, 403).await;
}

#[tokio::test]
async fn evidence_and_skills_use_current_permissions() {
    let app = pilot();
    let q = json!({"sources":["Sales","Support","Operations"],"term":"Northwind","skill":"Renewal brief"});
    request(&app, "POST", "/ask", q.clone(), 403).await;
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"skill:Renewal brief","installed":true}),
        200,
    )
    .await;
    let answer = request(&app, "POST", "/conversations", q.clone(), 200).await;
    assert_eq!(answer["evidence"].as_array().unwrap().len(), 3);
    assert_eq!(answer["evidence"][0]["source"], "Sales");
    assert!(answer["instruction"].as_str().unwrap().contains("renewal"));
    assert!(answer["summary"].is_null());
    let state = request(&app, "GET", "/desk", Value::Null, 200).await;
    assert_eq!(state["history"][0]["id"], answer["chat"]);
    assert!(!state.to_string().contains("Northwind · Renewal"));
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"connector:Support","installed":false}),
        200,
    )
    .await;
    request(&app, "POST", "/ask", q, 403).await;
    assert_eq!(
        request(&app, "GET", "/desk", Value::Null, 200).await["history"],
        json!([])
    );
    request(
        &app,
        "POST",
        "/ask",
        json!({"term":"Northwind","sources":["Stores","Sales"]}),
        403,
    )
    .await;
    request(
        &app,
        "POST",
        "/ask",
        json!({"term":"Northwind","sources":["Sales"],"role":"director"}),
        422,
    )
    .await;
    request(
        &app,
        "POST",
        "/ask",
        json!({"term":"x OR '","sources":["Sales"]}),
        422,
    )
    .await;
}

#[tokio::test]
async fn agents_recheck_access_and_cadence() {
    let app = pilot();
    let q = json!({"term":"Northwind","sources":["Sales"]});
    let agent = request(
        &app,
        "POST",
        "/agents",
        json!({"name":"Renewals","query":q,"cadence":"Every Monday","active":true}),
        200,
    )
    .await;
    let path = format!("/agents/{}/run", agent["id"].as_str().unwrap());
    request(&app, "POST", &path, json!({}), 200).await;
    assert_eq!(
        request(&app, "GET", "/desk", Value::Null, 200).await["runs"][0]["count"],
        1
    );
    request(
        &app,
        "PUT",
        "/store/apps",
        json!({"id":"connector:Sales","installed":false}),
        200,
    )
    .await;
    request(&app, "POST", &path, json!({}), 403).await;
    let d = request(&app, "GET", "/desk", Value::Null, 200).await;
    for name in ["runs", "agents", "history"] {
        assert_eq!(d[name], json!([]));
    }
    let app = cortex::workspace(
        &DEMO.replace("scheduler = true", "scheduler = false"),
        ":memory:",
        "hold".into(),
        false,
    )
    .unwrap();
    request(
        &app,
        "POST",
        "/agents",
        json!({"name":"Test","query":q,"active":true,"cadence":"Every Monday"}),
        403,
    )
    .await;
}

#[tokio::test]
async fn bilingual_trade_and_operations_boundary() {
    let options = cortex::trade::Options::default();
    let app = cortex::trade::router(options).unwrap();
    let review = request(
        &app,
        "POST",
        "/review",
        json!({"question":"Did the promotion earn more?"}),
        200,
    )
    .await;
    assert_eq!(
        review["changes"],
        json!({"sales_pct":10,"profit_cad":-14000,"margin_bps":-400,"stockout_pp":4,"sales_effect_cad":30000,"rate_effect_cad":-44000})
    );
    assert!(review["answer"].as_str().unwrap().contains("fell"));
    assert_eq!(review["basis"][1]["profit_cad"], 286000);
    let fr = request(
        &app,
        "POST",
        "/review",
        json!({"question":"La promotion a-t-elle rapporté davantage ?","language":"fr"}),
        200,
    )
    .await;
    assert_eq!(fr["changes"], review["changes"]);
    assert!(fr["answer"].as_str().unwrap().contains("semaines"));
    request(
        &app,
        "POST",
        "/review",
        json!({"question":"Which sales were in Alaska?"}),
        400,
    )
    .await;
    let app = cortex::trade::router(cortex::trade::Options {
        role: "operations".into(),
        ..Default::default()
    })
    .unwrap();
    request(&app, "POST", "/review", json!({"question":"profit"}), 403).await;
    request(
        &app,
        "POST",
        "/review",
        json!({"question":"profit","role":"director"}),
        422,
    )
    .await;
    let stock = request(
        &app,
        "POST",
        "/review",
        json!({"question":"stockouts"}),
        200,
    )
    .await;
    assert_eq!(stock["changes"], json!({"stockout_pp":4}));
    assert!(stock.get("basis").is_none());
}

#[test]
fn native_cli_documents_all_commands() {
    let cmd = env!("CARGO_BIN_EXE_cortex");
    for (name, flag) in [
        ("serve", "--shared"),
        ("trade", "--warehouse"),
        ("smoke", "--port"),
        ("benchmark", "--seconds"),
    ] {
        let output = std::process::Command::new(cmd)
            .args([name, "--help"])
            .output()
            .unwrap();
        assert!(output.status.success() && String::from_utf8_lossy(&output.stdout).contains(flag));
    }
}

#[tokio::test]
async fn shared_and_standalone_reject_untrusted_inputs() {
    assert!(cortex::workspace(DEMO, ":memory:", "hold".into(), true).is_err());
    assert!(cortex::workspace("unrecognized = true", ":memory:", "hold".into(), false).is_err());
    let app = pilot();
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/")
                .header("host", "outside.invalid")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(res.status(), 400);
    let r = request(
        &app,
        "POST",
        "/ask",
        json!({"term":"private_demo","sources":["Sales"],"role":"demo"}),
        422,
    )
    .await;
    assert!(!r.to_string().contains("private_demo"));
    for (path, status) in [
        ("/iris", 200),
        ("/store", 200),
        ("/ui/iris.css", 200),
        ("/ui/client.js", 200),
        ("/ui/design.js", 200),
        ("/ui/lib.rs", 404),
    ] {
        let r = app
            .clone()
            .oneshot(
                Request::builder()
                    .uri(path)
                    .header("host", "localhost")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(r.status(), status);
        assert_eq!(r.headers()["cache-control"], "no-store");
    }
}
#[tokio::test]
async fn every_published_demo_source_has_evidence() {
    let app = pilot();
    let cap = request(&app, "GET", "/capabilities", Value::Null, 200).await;
    for name in cap["sources"].as_array().unwrap() {
        let result = request(
            &app,
            "POST",
            "/ask",
            json!({"term":"Northwind","sources":[name]}),
            200,
        )
        .await;
        assert_eq!(&result["evidence"][0]["source"], name);
    }
}
