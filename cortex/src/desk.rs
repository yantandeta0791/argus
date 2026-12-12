use crate::{db::Catalog, *};
use axum::{
    extract::Query,
    routing::{get, post, put},
};
use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;

pub fn routes() -> Router<App> {
    Router::new()
        .route("/desk", get(desk))
        .route("/projects", post(project))
        .route("/knowledge", get(knowledge))
        .route("/store/apps", get(store).put(install))
        .route("/pins", put(pin))
        .route("/favorites", put(favorite))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    id: String,
    installed: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pin {
    app: String,
    pin: bool,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Project {
    id: Option<String>,
    name: String,
    #[serde(default)]
    notes: String,
    #[serde(default)]
    pin: bool,
    #[serde(default)]
    files: Vec<String>,
    #[serde(default)]
    chats: Vec<String>,
}

#[derive(Deserialize)]
struct Search {
    #[serde(default)]
    q: String,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Ask {
    pub sources: Vec<String>,
    pub term: String,
    pub skill: Option<String>,
    #[serde(default = "default_question")]
    pub question: String,
    #[serde(default = "english")]
    pub language: String,
}

fn english() -> String {
    "en".into()
}

fn default_question() -> String {
    "Summarize the findings".into()
}

impl Ask {
    pub fn validate(&self) -> Result<()> {
        let letters = |x: char| x.is_alphanumeric();
        if !self.term.chars().next().is_some_and(letters)
            || self.term.chars().count() > 80
            || !self
                .term
                .chars()
                .all(|x| letters(x) || x == ' ' || x == '-')
            || self.question.chars().count() > 400
            || !matches!(self.language.as_str(), "en" | "fr")
            || !(1..=8).contains(&self.sources.len())
        {
            return Err(INVALID);
        }
        if !config::unique(&self.sources) {
            return Err(Error(StatusCode::BAD_REQUEST));
        }
        Ok(())
    }
    pub fn usable(&self, c: &Config, u: &User, a: &Catalog) -> bool {
        c.approved(u, &self.sources)
            && self.sources.iter().all(|s| enabled(a, s))
            && self.skill.as_ref().is_none_or(|name| {
                a.get(&format!("skill:{name}"))
                    .is_some_and(|s| s["installed"] == true)
                    && c.skills
                        .get(name)
                        .is_some_and(|s| config::same(&s.sources, &self.sources))
            })
    }
}

fn visible(v: &Value, c: &Config, u: &User, a: &Catalog) -> bool {
    serde_json::from_value::<Ask>(v["query"].clone()).is_ok_and(|q| q.usable(c, u, a))
}

fn assets(db: &Db<&Connection>, c: &Config, a: &Catalog, q: &str) -> Result<Vec<Value>> {
    let terms = q
        .split(|ch: char| !ch.is_alphanumeric() && ch != '_')
        .filter(|w| !w.is_empty())
        .take(12)
        .map(|w| format!("\"{w}\"*"))
        .collect::<Vec<_>>()
        .join(" AND ");
    let names: Vec<String> = if terms.is_empty() {
        c.knowledge.keys().cloned().collect()
    } else {
        let mut stmt =
            db.0.prepare_cached("SELECT name FROM assets WHERE assets MATCH ? ORDER BY rank")?;
        stmt.query_map([terms], |r| r.get(0))?
            .collect::<rusqlite::Result<_>>()?
    };
    Ok(names
        .iter()
        .filter_map(|n| {
            let asset = c.knowledge.get(n)?;
            if !enabled(a, &asset.source) {
                return None;
            }
            let mut v = json!(asset);
            v["name"] = json!(n);
            v["domain"] = json!(c.sources[&asset.source].domain);
            Some(v)
        })
        .collect())
}

async fn knowledge(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Query(search): Query<Search>,
) -> Reply {
    if search.q.chars().count() > 256 {
        return Err(INVALID);
    }
    app.db(move |db, c| Ok(Json(json!(assets(db, c, &db.catalog(c, &u)?, &search.q)?))))
        .await
}

async fn store(State(app): State<App>, Extension(u): Extension<User>) -> Reply {
    app.db(move |db, c| {
        Ok(Json(json!(
            db.catalog(c, &u)?.into_values().collect::<Vec<_>>()
        )))
    })
    .await
}

async fn install(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(change): Json<Change>,
) -> Reply {
    app.db(move |db, c| {
        let a = db.catalog(c, &u)?;
        let item = a.get(&change.id).ok_or(MISSING)?;
        if change.installed && item["ready"] != true {
            return Err(CONFLICT);
        }
        if !change.installed {
            db.save(&u.principal, "pin", Some(&change.id), json!({"pin":false}))?;
        }
        db.0.execute(
            "INSERT OR REPLACE INTO apps(principal,app,enabled) VALUES(?,?,?)",
            rusqlite::params![u.principal, change.id, change.installed],
        )?;
        Ok(Json(json!(
            db.catalog(c, &u)?.into_values().collect::<Vec<_>>()
        )))
    })
    .await
}

async fn pin(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Pin>,
) -> Reply {
    app.db(move |db, c| {
        if !db
            .catalog(c, &u)?
            .get(&data.app)
            .is_some_and(|v| v["installed"] == true)
        {
            return Err(DENIED);
        }
        Ok(Json(db.save(
            &u.principal,
            "pin",
            Some(&data.app),
            json!({"pin":data.pin}),
        )?))
    })
    .await
}

async fn project(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(mut data): Json<Project>,
) -> Reply {
    data.name = data.name.trim().into();
    if !(1..=80).contains(&data.name.chars().count())
        || data.files.len() > 100
        || data.chats.len() > 100
        || data.notes.chars().count() > 1200
    {
        return Err(INVALID);
    }
    app.db(move |db, c| {
        let a = db.catalog(c, &u)?;
        if let Some(id) = &data.id {
            db.one(&u.principal, "project", id)?;
        }
        for name in &data.files {
            if !c
                .knowledge
                .get(name)
                .is_some_and(|r| enabled(&a, &r.source))
            {
                return Err(DENIED);
            }
        }
        for id in &data.chats {
            if !visible(&db.one(&u.principal, "chat", id)?, c, &u, &a) {
                return Err(DENIED);
            }
        }
        Ok(Json(db.save(
            &u.principal,
            "project",
            data.id.as_deref(),
            json!(data),
        )?))
    })
    .await
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Favorite {
    kind: String,
    key: String,
    saved: bool,
}

async fn favorite(
    State(app): State<App>,
    Extension(u): Extension<User>,
    Json(data): Json<Favorite>,
) -> Reply {
    app.db(move |db, c| {
        let a = db.catalog(c, &u)?;
        let permitted = match data.kind.as_str() {
            "knowledge" => c
                .knowledge
                .get(&data.key)
                .is_some_and(|r| enabled(&a, &r.source)),
            "agent" | "chat" => visible(&db.one(&u.principal, &data.kind, &data.key)?, c, &u, &a),
            _ => return Err(INVALID),
        };
        if !permitted {
            return Err(DENIED);
        }
        let id = format!("{}:{}", data.kind, data.key);
        if data.saved {
            db.save(
                &u.principal,
                "favorite",
                Some(&id),
                json!({"kind":data.kind,"key":data.key}),
            )?;
        } else {
            db.0.execute(
                "DELETE FROM desk WHERE principal=? AND kind='favorite' AND id=?",
                [&u.principal, &id],
            )?;
        }
        Ok(Json(json!({"saved":data.saved})))
    })
    .await
}

async fn desk(State(app): State<App>, Extension(u): Extension<User>) -> Reply {
    app.db(move |db, c| {
        let a = db.catalog(c, &u)?;
        let knowledge = assets(db, c, &a, "")?;
        let files: HashSet<_> = knowledge
            .iter()
            .filter_map(|r| r["name"].as_str())
            .collect();
        let rows = |key| db.rows(&u.principal, key);
        let allowed = |key| -> Result<Vec<Value>> {
            Ok(rows(key)?
                .into_iter()
                .filter(|r| visible(r, c, &u, &a))
                .collect())
        };
        let history = allowed("chat")?;
        let agents = allowed("agent")?;
        let chats: HashSet<_> = history.iter().filter_map(|r| r["id"].as_str()).collect();
        let featured: Vec<_> = c
            .featured
            .iter()
            .filter(|name| files.contains(name.as_str()))
            .collect();
        let favorites: Vec<_> = rows("favorite")?
            .into_iter()
            .filter(|v| {
                let Some(key) = v["key"].as_str() else {
                    return false;
                };
                match v["kind"].as_str() {
                    Some("knowledge") => files.contains(key),
                    Some("chat") => chats.contains(key),
                    Some("agent") => agents.iter().any(|a| a["id"] == key),
                    _ => false,
                }
            })
            .collect();
        let mut projects = rows("project")?;
        for p in &mut projects {
            for (field, ids) in [("files", &files), ("chats", &chats)] {
                p[field]
                    .as_array_mut()
                    .ok_or(UNAVAILABLE)?
                    .retain(|id| id.as_str().is_some_and(|s| ids.contains(s)));
            }
        }
        let pins: Vec<_> = rows("pin")?
            .into_iter()
            .filter(|r| {
                r["pin"] == true
                    && r["id"]
                        .as_str()
                        .and_then(|n| a.get(n))
                        .is_some_and(|item| item["installed"] == true)
            })
            .map(|r| r["id"].clone())
            .collect();
        let runs: Vec<_> = rows("run")?
            .into_iter()
            .filter(|r| {
                r["chat"].as_str().is_some_and(|id| chats.contains(id)) || visible(r, c, &u, &a)
            })
            .collect();
        Ok(Json(json!({
            "favorites": favorites,
            "featured": featured,
            "history": history,
            "projects": projects,
            "knowledge": knowledge,
            "agents": agents,
            "runs": runs,
            "pins": pins,
            "role": u.role,
            "admin": u.admin,
            "scheduler": c.scheduler
        })))
    })
    .await
}
