use crate::{desk::Ask, *};
use axum::{extract::Path, routing::post};
use chrono::{Datelike, Timelike, Utc, Weekday};
use serde::{Deserialize, Serialize};
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Agent {
    name: String,
    id: Option<String>,
    query: Ask,
    #[serde(default = "manual")]
    cadence: String,
    #[serde(default)]
    active: bool,
}

fn manual() -> String {
    "Manual".into()
}

pub fn routes() -> Router<App> {
    Router::new()
        .route("/agents", post(save))
        .route("/agents/{id}/run", post(run))
}

async fn save(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(a): Json<Agent>,
) -> Reply {
    if !(1..=60).contains(&a.name.trim().chars().count())
        || !matches!(
            a.cadence.as_str(),
            "Manual" | "Every Monday" | "Every weekday" | "Every Friday"
        )
    {
        return Err(INVALID);
    }
    a.query.validate()?;
    if a.active && (!app.cfg.scheduler || a.cadence == "Manual") {
        return Err(DENIED);
    }
    app.db(move |db, c| {
        if !a.query.usable(c, &u, &db.catalog(c, &u)?) {
            return Err(DENIED);
        }
        if let Some(id) = &a.id {
            db.one(&u.principal, "agent", id)?;
        }
        Ok(Json(db.save(
            &u.principal,
            "agent",
            a.id.as_deref(),
            json!(a),
        )?))
    })
    .await
}

async fn run(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Path(id): Path<String>,
) -> Reply {
    let principal = u.principal.clone();
    let a = app
        .db(move |db, _| db.one(&principal, "agent", &id))
        .await?;
    execute(&app, u, a).await
}

async fn execute(app: &App, u: User, a: Value) -> Reply {
    let name = a["name"].as_str().ok_or(UNAVAILABLE)?.to_owned();
    let q = serde_json::from_value(a["query"].clone())?;
    let result = review::execute(app, u.clone(), q, true, Some(name.clone())).await;
    if matches!(result, Err(Error(StatusCode::SERVICE_UNAVAILABLE))) {
        app.db(move |db, _| {
            db.save(
                &u.principal,
                "run",
                None,
                json!({
                    "name": name,
                    "query": a["query"],
                    "status": "Failed",
                    "chat": null,
                    "count": 0,
                    "unavailable": []
                }),
            )
        })
        .await?;
    }
    result
}

fn due(a: &Value, day: Weekday) -> bool {
    a["active"] == true
        && match a["cadence"].as_str() {
            Some("Every weekday") => !matches!(day, Weekday::Sat | Weekday::Sun),
            Some("Every Monday") => day == Weekday::Mon,
            Some("Every Friday") => day == Weekday::Fri,
            _ => false,
        }
}

async fn tick(app: &App, now: chrono::DateTime<Utc>) -> Result<()> {
    let local = now.with_timezone(&chrono_tz::America::Toronto);
    if !app.cfg.scheduler || app.cfg.entra.is_some() || local.hour() != 9 {
        return Ok(());
    }
    let date = local.date_naive().to_string();
    let day = local.weekday();
    let list = app.db(|db, _| db.rows("standalone", "agent")).await?;
    for a in list.into_iter().filter(|a| due(a, day)) {
        let date = date.clone();
        let claim = app
            .db(move |db, _| {
                let id = a["id"].as_str().ok_or(UNAVAILABLE)?;
                if db.one("standalone", "agent", id)? != a {
                    return Ok(None);
                }
                match db.one("standalone", "schedule", id) {
                    Ok(last) if last["date"] == date => return Ok(None),
                    Ok(_) | Err(Error(StatusCode::NOT_FOUND)) => {}
                    Err(e) => return Err(e),
                }
                db.save("standalone", "schedule", Some(id), json!({"date":date}))?;
                Ok(Some(a))
            })
            .await?;
        if let Some(agent) = claim
            && let Err(e) = execute(app, app.cfg.operator(), agent).await
        {
            eprintln!("Scheduled review status={}", e.0.as_u16())
        }
    }
    Ok(())
}

pub fn start(app: &App) {
    if !app.cfg.scheduler {
        return;
    }
    let storage = Arc::downgrade(&app.storage);
    let cfg = app.cfg.clone();
    let net = app.net.clone();
    let withdraw = app.withdraw.clone();
    tokio::spawn(async move {
        while let Some(storage) = storage.upgrade() {
            let app = App {
                storage,
                cfg: cfg.clone(),
                net: net.clone(),
                withdraw: withdraw.clone(),
            };
            if tick(&app, Utc::now()).await.is_err() {
                eprintln!("Scheduler cycle unavailable")
            }
            drop(app);
            tokio::time::sleep(std::time::Duration::from_secs(30)).await;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn claim_once_in_toronto() {
        use chrono::TimeZone;
        let cfg = Config::load(include_str!("../../docs/iris.toml"), false).unwrap();
        let db = Db::open(":memory:", &cfg).unwrap();
        let app = App {
            storage: Arc::new(Mutex::new(db)),
            cfg: Arc::new(cfg),
            net: http::Network::new().unwrap(),
            withdraw: "hold".into(),
        };
        let a = Agent {
            name: "scheduled".into(),
            id: None,
            query: serde_json::from_value(json!({
                "term": "Northwind",
                "sources": ["Sales"]
            }))
            .unwrap(),
            cadence: "Every Monday".into(),
            active: true,
        };
        let _ = save(State(app.clone()), Extension(app.cfg.operator()), Json(a))
            .await
            .unwrap();
        for hour in [13, 14, 14, 15] {
            tick(
                &app,
                Utc.with_ymd_and_hms(2026, 12, 14, hour, 5, 0).unwrap(),
            )
            .await
            .unwrap()
        }
        assert_eq!(
            app.db(|db, _| db.rows("standalone", "run"))
                .await
                .unwrap()
                .len(),
            1
        );
    }
}
