use crate::db::POLICY;
use crate::{db::Catalog, desk::Ask, *};
use axum::routing::{post, put};
pub fn routes() -> Router<App> {
    Router::new()
        .route("/ask", post(ask))
        .route("/conversations", post(chat))
        .route("/feedback", put(feedback))
        .route("/admin/traces", get(traces))
}

async fn ask(State(app): State<App>, Extension(u): Extension<User>, Json(q): Json<Ask>) -> Reply {
    execute(&app, u, q, false, None).await
}

async fn chat(State(app): State<App>, Extension(u): Extension<User>, Json(q): Json<Ask>) -> Reply {
    execute(&app, u, q, true, None).await
}

fn authorize(c: &Config, u: &User, a: &Catalog, q: &Ask) -> Result<bool> {
    if !q.usable(c, u, a) {
        return Err(DENIED);
    }
    Ok(q.sources
        .iter()
        .all(|n| a[&format!("connector:{n}")]["inference"] == true))
}

impl App {
    async fn check(&self, user: &User, query: &Ask) -> Result<bool> {
        let u = user.clone();
        let q = query.clone();
        self.db(move |db, c| authorize(c, &u, &db.catalog(c, &u)?, &q))
            .await
    }
}

pub async fn execute(
    app: &App,
    u: User,
    mut q: Ask,
    persist: bool,
    agent: Option<String>,
) -> Reply {
    let started = std::time::Instant::now();
    q.validate()?;
    let initial = app.check(&u, &q).await?;
    let original = json!(q);
    if let Some(skill) = &q.skill {
        q.question = app.cfg.skills[skill].instruction.clone()
    }
    let rows = futures::future::join_all(q.sources.iter().map(|n| {
        connectors::retrieve(
            &app.net,
            n,
            &app.cfg.sources[n],
            &q.term,
            u.credentials.get(n),
        )
    }))
    .await;
    let mut missing = vec![];
    let mut hits = vec![];
    for (n, r) in q.sources.iter().zip(rows) {
        if let Some(mut r) = r {
            hits.append(&mut r)
        } else {
            missing.push(n.clone())
        }
    }
    if missing.len() == q.sources.len() {
        return Err(UNAVAILABLE);
    }
    let current = app.check(&u, &q).await?;
    let mut summary = if initial && current && missing.is_empty() && !hits.is_empty() {
        providers::summarize(&app.net, &app.cfg.model, &q, &hits).await
    } else {
        None
    };
    app.db(move |db, c| {
        if !authorize(c, &u, &db.catalog(c, &u)?, &q)? {
            summary = None
        }
        let mut response = json!({
            "evidence": hits,
            "summary": summary,
            "provider": c.model.provider,
            "instruction": q.skill.as_ref().map(|_|&q.question),
            "unavailable": missing
        });
        if persist {
            let trace = db.save(
                POLICY,
                "trace",
                None,
                json!({
                    "records": hits.len(),
                    "sources": q.sources.len(),
                    "missing": missing.len(),
                    "mode": if summary.is_some() { c.model.provider.as_str() } else { "off" },
                    "agent": agent.is_some(),
                    "rating": null,
                    "elapsed_ms": started.elapsed().as_millis()
                }),
            )?;
            db.0.execute(
                "DELETE FROM desk WHERE rowid IN (
                    SELECT rowid FROM desk WHERE principal=? AND kind='trace'
                    ORDER BY rowid DESC LIMIT -1 OFFSET 100
                )",
                [POLICY],
            )?;
            response["trace"] = trace["id"].clone();
            let chat = db.save(
                &u.principal,
                "chat",
                None,
                json!({"query": original, "trace": trace["id"]}),
            )?;
            response["chat"] = chat["id"].clone();
            if let Some(name) = agent {
                db.save(
                    &u.principal,
                    "run",
                    None,
                    json!({
                        "chat": chat["id"],
                        "name": name,
                        "count": hits.len(),
                        "unavailable": missing,
                        "status": if missing.is_empty(){"Complete"}else{"Partial"}
                    }),
                )?;
            }
        }
        Ok(Json(response))
    })
    .await
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Feedback {
    chat: String,
    rating: String,
}

async fn feedback(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Feedback>,
) -> Reply {
    if !matches!(data.rating.as_str(), "helpful" | "needs_review") {
        return Err(INVALID);
    }
    app.db(move |db, c| {
        let chat = db.one(&u.principal, "chat", &data.chat)?;
        let q: Ask = serde_json::from_value(chat["query"].clone())?;
        authorize(c, &u, &db.catalog(c, &u)?, &q)?;
        let trace = chat["trace"].as_str().ok_or(CONFLICT)?;
        // Updating in place preserves the creation order used for retention.
        let updated = db.0.execute(
            "UPDATE desk SET body=json_set(body,'$.rating',?)
             WHERE principal=? AND kind='trace' AND id=?",
            [data.rating.as_str(), POLICY, trace],
        )?;
        if updated != 1 {
            return Err(CONFLICT);
        }
        Ok(Json(json!({"rating":data.rating})))
    })
    .await
}

async fn traces(State(app): State<App>, Extension(u): Extension<User>) -> Reply {
    if !u.admin {
        return Err(DENIED);
    }
    app.db(|db, _| Ok(Json(Value::Array(db.rows(POLICY, "trace")?))))
        .await
}
