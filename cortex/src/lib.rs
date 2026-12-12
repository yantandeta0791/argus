mod agents;
mod config;
mod connectors;
mod db;
mod desk;
mod governance;
mod http;
mod identity;
mod providers;
mod review;
use axum::{
    Extension, Json, Router,
    extract::{Request, State},
    http::StatusCode,
    middleware::{self, Next},
    response::{Html, IntoResponse, Response},
    routing::get,
};
use config::{Config, User};
use db::{Db, enabled};
use serde_json::{Value, json};
use std::{
    path::PathBuf,
    sync::{Arc, Mutex},
};

#[derive(Debug, Clone, Copy)]
struct Error(StatusCode);
type Result<T> = std::result::Result<T, Error>;
type Reply = Result<Json<Value>>;
const INVALID: Error = Error(StatusCode::UNPROCESSABLE_ENTITY);
const DENIED: Error = Error(StatusCode::FORBIDDEN);
const MISSING: Error = Error(StatusCode::NOT_FOUND);
const CONFLICT: Error = Error(StatusCode::CONFLICT);
const UNAVAILABLE: Error = Error(StatusCode::SERVICE_UNAVAILABLE);
const LOGIN: Error = Error(StatusCode::UNAUTHORIZED);
impl From<rusqlite::Error> for Error {
    fn from(_: rusqlite::Error) -> Self {
        UNAVAILABLE
    }
}

impl From<serde_json::Error> for Error {
    fn from(_: serde_json::Error) -> Self {
        INVALID
    }
}

impl IntoResponse for Error {
    fn into_response(self) -> Response {
        (self.0, Json(json!({"detail":self.0.canonical_reason()}))).into_response()
    }
}

fn uid() -> String {
    uuid::Uuid::new_v4().simple().to_string()
}

fn active(path: &std::path::Path) -> bool {
    matches!(path.try_exists(), Ok(false))
}

#[derive(Clone)]
struct App {
    net: http::Network,
    cfg: Arc<Config>,
    storage: Arc<Mutex<Db>>,
    withdraw: PathBuf,
}

impl App {
    async fn db<T: Send + 'static>(
        &self,
        op: impl FnOnce(&Db<&rusqlite::Connection>, &Config) -> Result<T> + Send + 'static,
    ) -> Result<T> {
        let state = self.clone();
        tokio::task::spawn_blocking(move || {
            let mut db = state.storage.lock().map_err(|_| UNAVAILABLE)?;
            if !active(&state.withdraw) {
                return Err(UNAVAILABLE);
            }
            let tx = db.0.transaction()?;
            let result = op(&Db(&*tx), &state.cfg)?;
            if !active(&state.withdraw) {
                return Err(UNAVAILABLE);
            }
            tx.commit()?;
            Ok(result)
        })
        .await
        .map_err(|_| UNAVAILABLE)?
    }
}

async fn authenticate(State(app): State<App>, mut req: Request, next: Next) -> Result<Response> {
    if !active(&app.withdraw) {
        return Err(UNAVAILABLE);
    }
    let user = if let Some(e) = &app.cfg.entra {
        let header = req
            .headers()
            .get("authorization")
            .and_then(|h| h.to_str().ok())
            .ok_or(LOGIN)?;
        identity::subject(&app.net, &app.net.keys, e, header).await?
    } else {
        app.cfg.operator()
    };
    req.extensions_mut().insert(user);
    let res = next.run(req).await;
    if !active(&app.withdraw) {
        return Err(UNAVAILABLE);
    }
    Ok(res)
}

async fn audit(State(local): State<bool>, req: Request, next: Next) -> Response {
    let host = req
        .headers()
        .get("host")
        .and_then(|v| v.to_str().ok())
        .and_then(|h| h.split(':').next());
    let mut res = if local && !matches!(host, Some("localhost" | "127.0.0.1" | "testserver")) {
        Error(StatusCode::BAD_REQUEST).into_response()
    } else {
        next.run(req).await
    };
    if res.status().is_client_error() {
        res = Error(res.status()).into_response()
    }
    let id = uid();
    eprintln!("decision={id} status={}", res.status().as_u16());
    let h = res.headers_mut();
    h.insert("cache-control", "no-store".parse().unwrap());
    h.insert("x-decision-id", id.parse().unwrap());
    h.insert("content-security-policy","default-src 'self'; frame-ancestors 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'".parse().unwrap());
    res
}

async fn caps(State(app): State<App>, Extension(u): Extension<User>) -> Reply {
    app.db(move |db, c| {
        let apps = db.catalog(c, &u)?;
        let sources: Vec<_> = c
            .sources
            .keys()
            .filter(|n| enabled(&apps, n))
            .cloned()
            .collect();
        let groups: Vec<_> = c
            .groups(&u)
            .iter()
            .filter(|g| g.iter().all(|n| enabled(&apps, n)))
            .collect();
        let synthetic = |n: &String| c.sources[n].kind == "sample";
        let suggested = groups
            .iter()
            .find(|g| g.iter().all(synthetic))
            .map(|v| v.as_slice())
            .unwrap_or_else(|| &sources[..sources.len().min(1)]);
        Ok(Json(json!({
            "groups": groups,
            "sources": sources,
            "suggested": suggested,
            "provider": c.model.provider,
            "mode": if sources.iter().all(synthetic){"SYNTHETIC"}else{"CONNECTED"}
        })))
    })
    .await
}

async fn home() -> Html<&'static str> {
    Html(include_str!("../ui/workspace.html"))
}

pub fn workspace(
    raw: &str,
    library: &str,
    withdraw: PathBuf,
    shared: bool,
) -> std::result::Result<Router, &'static str> {
    build(
        raw,
        library,
        withdraw,
        shared,
        http::Network::new().map_err(|_| "HTTP initialization failed")?,
    )
}

fn build(
    raw: &str,
    library: &str,
    withdraw: PathBuf,
    shared: bool,
    net: http::Network,
) -> std::result::Result<Router, &'static str> {
    let cfg = Config::load(raw, shared)?;
    let storage = Db::open(library, &cfg).map_err(|_| "Cannot initialize workspace database")?;
    let local = cfg.entra.is_none();
    let app = App {
        net,
        cfg: Arc::new(cfg),
        storage: Arc::new(Mutex::new(storage)),
        withdraw,
    };
    agents::start(&app);
    let api = Router::new()
        .merge(agents::routes())
        .merge(review::routes())
        .merge(governance::routes())
        .merge(desk::routes())
        .route("/capabilities", get(caps))
        .route_layer(middleware::from_fn_with_state(app.clone(), authenticate));
    Ok(api
        .route("/", get(home))
        .route("/iris", get(home))
        .route("/store", get(home))
        .route(
            "/ui/client.js",
            get(|| async {
                (
                    [("content-type", "text/javascript")],
                    include_str!("../ui/client.js"),
                )
            }),
        )
        .route(
            "/ui/design.js",
            get(|| async {
                (
                    [("content-type", "text/javascript")],
                    include_str!("../ui/design.js"),
                )
            }),
        )
        .route(
            "/ui/flows.js",
            get(|| async {
                (
                    [("content-type", "text/javascript")],
                    include_str!("../ui/flows.js"),
                )
            }),
        )
        .route(
            "/ui/iris.css",
            get(|| async {
                (
                    [("content-type", "text/css")],
                    include_str!("../ui/iris.css"),
                )
            }),
        )
        .layer(middleware::from_fn_with_state(local, audit))
        .with_state(app))
}

pub mod checks;
#[cfg(test)]
mod connected_tests;
pub mod trade;
