use crate::*;
use axum::body::{Body, to_bytes};
use std::time::{Duration, Instant};
use tower::ServiceExt;
pub async fn smoke(port: u16) -> std::result::Result<(), &'static str> {
    let client = http::Network::new().map_err(|_| "HTTP unavailable")?.client;
    for (language, question) in [
        ("en", "Did the promotion earn more?"),
        ("fr", "La promotion a-t-elle rapporté davantage ?"),
    ] {
        let response = client
            .post(format!("http://127.0.0.1:{port}/review"))
            .json(&json!({"question":question,"language":language}))
            .send()
            .await
            .map_err(|_| "Trade review unavailable")?;
        if !response.status().is_success() || !response.headers().contains_key("x-decision-id") {
            return Err("Review request failed");
        }
        let data: Value = response.json().await.map_err(|_| "Invalid review")?;
        if data["release"] != "demo-v1"
            || data["changes"]
                != json!({
                    "sales_pct": 10,
                    "profit_cad": -14000,
                    "margin_bps": -400,
                    "stockout_pp": 4,
                    "sales_effect_cad": 30000,
                    "rate_effect_cad": -44000
                })
        {
            return Err("Unexpected review outcome");
        }
    }
    println!("English and French release checks passed.");
    Ok(())
}

async fn sample(app: &Router, names: &[&str]) -> std::result::Result<(), &'static str> {
    let req = Request::builder()
        .method("POST")
        .uri("/ask")
        .header("host", "localhost")
        .header("content-type", "application/json")
        .body(Body::from(
            json!({"term":"Northwind","sources":names}).to_string(),
        ))
        .unwrap();
    let r = app.clone().oneshot(req).await.unwrap();
    let data = to_bytes(r.into_body(), 100000)
        .await
        .map_err(|_| "Bad response")?;
    let v: Value = serde_json::from_slice(&data).map_err(|_| "Invalid JSON")?;
    if v["evidence"].as_array().map(Vec::len) != Some(names.len()) {
        return Err("Incomplete response");
    }
    Ok(())
}

pub async fn benchmark(seconds: u64) -> std::result::Result<(), &'static str> {
    let mut net = http::Network::new().map_err(|_| "HTTP unavailable")?;
    net.secret = |_| Some("synthetic".into());
    net.handler = Some(Arc::new(|_| {
        Box::pin(async {
            tokio::time::sleep(Duration::from_millis(40)).await;
            Some(json!({"items":[{"id":"synthetic","title":"Northwind"}]}))
        })
    }));
    let names = ["a", "b", "c", "d"];
    let mut cfg = String::from("[combinations]\nsales=[['a','b','c','d']]\n");
    for n in names {
        cfg.push_str(&format!("[sources.{n}]\nkind='plugin'\ndomain='{n}'\naudience=['sales']\nendpoint='https://fixture.invalid'\ncredential_env='FIXTURE'\n"))
    }
    let app = build(&cfg, ":memory:", "runs/cortex.withdrawn".into(), false, net)?;
    let start = Instant::now();
    let mut serial = vec![];
    let mut parallel = vec![];
    while start.elapsed().as_secs() < seconds || serial.len() < 10 {
        let t = Instant::now();
        for n in names {
            sample(&app, &[n]).await?
        }
        serial.push(t.elapsed().as_secs_f64() * 1000.);
        let t = Instant::now();
        sample(&app, &names).await?;
        parallel.push(t.elapsed().as_secs_f64() * 1000.);
    }
    for (label, times) in [
        ("Four sequential requests", &mut serial),
        ("One parallel request", &mut parallel),
    ] {
        times.sort_by(f64::total_cmp);
        let n = times.len();
        let percentile = |q: f64| {
            let at = (n - 1) as f64 * q;
            let i = at as usize;
            times[i] + at.fract() * (times[at.ceil() as usize] - times[i])
        };
        println!(
            "{label} n={n} p50={:.1} p95={:.1} ms",
            percentile(0.5),
            percentile(0.95)
        );
    }
    println!("Zero incomplete responses.");
    Ok(())
}
