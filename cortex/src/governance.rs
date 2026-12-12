use crate::{db::POLICY, *};
use axum::routing::post;
use serde::Deserialize;
use std::collections::BTreeMap;
pub fn routes() -> Router<App> {
    Router::new()
        .route("/requests", post(request))
        .route("/admin", get(overview))
        .route("/admin/decision", post(decide))
        .route("/admin/revoke", post(revoke))
        .route("/admin/model", post(model))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Access {
    source: String,
    reason: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    id: String,
    approve: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Grant {
    id: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Policy {
    domain: String,
    provider: String,
}

async fn request(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Access>,
) -> Reply {
    if !(1..=300).contains(&data.reason.trim().chars().count()) {
        return Err(INVALID);
    }
    app.db(move |db, c| {
        let a = db.catalog(c, &u)?;
        let item = a.get(&format!("connector:{}", data.source)).ok_or(DENIED)?;
        if item["locked"] != true {
            return Err(DENIED);
        }
        if item["pending"] == true {
            return Err(CONFLICT);
        }
        Ok(Json(db.save(
            POLICY,
            "request",
            None,
            json!({
                "source": data.source,
                "reason": data.reason.trim(),
                "principal": u.principal,
                "status": "pending"
            }),
        )?))
    })
    .await
}

async fn overview(State(app): State<App>, Extension(u): Extension<User>) -> Reply {
    if !u.admin {
        return Err(DENIED);
    }
    app.db(|db, c| {
        let r = db.rows(POLICY, "request")?;
        let select = |status: &str| {
            r.iter()
                .filter(|v| v["status"] == status)
                .cloned()
                .collect::<Vec<_>>()
        };
        let policies = db.rows(POLICY, "model")?;
        let mut counts = BTreeMap::new();
        for s in c.sources.values() {
            *counts.entry(&s.domain).or_insert(0) += 1;
        }
        let domains: Vec<_> = counts
            .into_iter()
            .map(|(n, count)| {
                let provider = policies
                    .iter()
                    .find(|r| r["id"] == *n)
                    .and_then(|r| r["provider"].as_str())
                    .unwrap_or(&c.model.provider);
                json!({
                    "name": n,
                    "count": count,
                    "provider": if provider==c.model.provider{provider}else{"off"}
                })
            })
            .collect();
        let mut activity = db.rows(POLICY, "audit")?;
        activity.truncate(100);
        let models = std::collections::BTreeSet::from(["off", c.model.provider.as_str()]);
        Ok(Json(json!({
            "requests": select("pending"),
            "grants": select("approved"),
            "activity": activity,
            "domains": domains,
            "models": models,
            "members": c.entra.as_ref().map_or(1,|e|e.users.len())
        })))
    })
    .await
}

async fn decide(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Decision>,
) -> Reply {
    review(
        app,
        u,
        data.id,
        if data.approve { "approved" } else { "declined" },
    )
    .await
}

async fn revoke(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Grant>,
) -> Reply {
    review(app, u, data.id, "revoked").await
}

async fn review(app: App, u: User, id: String, status: &'static str) -> Reply {
    if !u.admin {
        return Err(DENIED);
    }
    app.db(move |db, c| {
        let mut r = db.one(POLICY, "request", &id)?;
        let expected = if status == "revoked" {
            "approved"
        } else {
            "pending"
        };
        if r["status"] != expected {
            return Err(CONFLICT);
        }
        let source = r["source"].as_str().ok_or(UNAVAILABLE)?;
        if status != "revoked" {
            if c.entra.is_some() && r["principal"] == u.principal {
                return Err(DENIED);
            }
            if !c.sources.contains_key(source) {
                return Err(MISSING);
            }
        }
        let event = format!("{status} · {source}");
        r["status"] = json!(status);
        db.save(POLICY, "request", Some(&id), r)?;
        Ok(Json(db.save(
            POLICY,
            "audit",
            None,
            json!({"actor":u.principal,"event":event,"request":id}),
        )?))
    })
    .await
}

async fn model(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Policy>,
) -> Reply {
    if !u.admin {
        return Err(DENIED);
    }
    app.db(move |db, c| {
        if (data.provider != "off" && data.provider != c.model.provider)
            || !c.sources.values().any(|s| s.domain == data.domain)
        {
            return Err(DENIED);
        }
        db.save(
            POLICY,
            "model",
            Some(&data.domain),
            json!({"provider":data.provider}),
        )?;
        Ok(Json(db.save(
            POLICY,
            "audit",
            None,
            json!({
                "actor": u.principal,
                "event": format!("{} · {}",data.domain,data.provider)
            }),
        )?))
    })
    .await
}
