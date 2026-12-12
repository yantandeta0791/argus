use crate::{config::*, *};
use indexmap::IndexMap;
use rusqlite::{Connection, OptionalExtension, params};
use std::collections::HashMap;

pub struct Db<T = Connection>(pub T);
pub type Catalog = IndexMap<String, Value>;
pub const POLICY: &str = "policy";
pub fn enabled(a: &Catalog, n: &str) -> bool {
    a.get(&format!("connector:{n}"))
        .is_some_and(|v| v["installed"] == true)
}

impl Db {
    pub fn open(path: &str, c: &Config) -> Result<Self> {
        let db = Connection::open(path)?;
        db.busy_timeout(std::time::Duration::from_millis(200))?;
        db.execute_batch("PRAGMA temp_store=MEMORY;
 CREATE TABLE IF NOT EXISTS apps(principal TEXT,app TEXT,enabled INTEGER NOT NULL,PRIMARY KEY(principal,app));
 CREATE TABLE IF NOT EXISTS desk(principal TEXT,kind TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(principal,kind,id));
 CREATE VIRTUAL TABLE temp.assets USING fts5(name,details);")?;
        for (n, a) in &c.knowledge {
            let text = format!(
                "{} {} {} {} {}",
                a.body, a.owner, a.kind, a.source, c.sources[&a.source].domain
            );
            db.execute("INSERT INTO assets VALUES(?,?)", params![n, text])?;
        }
        Ok(Db(db))
    }
}
impl<T: std::ops::Deref<Target = Connection>> Db<T> {
    pub fn rows(&self, user: &str, kind: &str) -> Result<Vec<Value>> {
        let mut stmt = self.0.prepare_cached(
            "SELECT body FROM desk WHERE principal=? AND kind=? ORDER BY rowid DESC",
        )?;
        stmt.query_map([user, kind], |row| row.get::<_, String>(0))?
            .map(|row| Ok(serde_json::from_str(&row?)?))
            .collect()
    }
    pub fn one(&self, user: &str, kind: &str, id: &str) -> Result<Value> {
        let text: String = self
            .0
            .query_row(
                "SELECT body FROM desk WHERE principal=? AND kind=? AND id=?",
                [user, kind, id],
                |row| row.get(0),
            )
            .optional()?
            .ok_or(MISSING)?;
        Ok(serde_json::from_str(&text)?)
    }
    pub fn save(&self, user: &str, kind: &str, id: Option<&str>, mut body: Value) -> Result<Value> {
        let key = id.map(str::to_owned).unwrap_or_else(uid);
        body["id"] = json!(key);
        body["updated"] =
            json!(chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true));
        self.0.execute(
            "INSERT OR REPLACE INTO desk(principal,kind,id,body) VALUES(?,?,?,?)",
            params![user, kind, key, body.to_string()],
        )?;
        Ok(body)
    }
    pub fn catalog(&self, c: &Config, u: &User) -> Result<Catalog> {
        let mut stmt = self
            .0
            .prepare_cached("SELECT app,enabled FROM apps WHERE principal=?")?;
        let prefs: HashMap<String, bool> = stmt
            .query_map([&u.principal], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<_>>()?;
        let mut apps = Catalog::new();
        let requests = self.rows(POLICY, "request")?;
        let policies = self.rows(POLICY, "model")?;
        for (n, s) in &c.sources {
            if !s.audience.contains(&u.role)
                || (s.kind != "sample" && !u.credentials.get(n).is_some_and(|v| !v.is_empty()))
            {
                continue;
            }
            let id = format!("connector:{n}");
            let status = requests
                .iter()
                .find(|r| r["principal"] == u.principal && r["source"] == *n)
                .and_then(|r| r["status"].as_str());
            let locked = s.approval_required && status != Some("approved");
            let installed = !locked && prefs.get(&id).copied().unwrap_or(s.installed_by_default);
            let inference = s.inference.contains(&c.model.provider)
                && !policies
                    .iter()
                    .any(|p| p["id"] == s.domain && p["provider"] != c.model.provider);
            let owner = if s.owner.is_empty() {
                &s.domain
            } else {
                &s.owner
            };
            let description = if s.description.is_empty() {
                format!("Search {} records.", s.domain)
            } else {
                s.description.clone()
            };
            apps.insert(
                id.clone(),
                json!({
                    "id": id,
                    "name": n,
                    "kind": "connector",
                    "adapter": s.kind,
                    "domain": s.domain,
                    "owner": owner,
                    "description": description,
                    "sources": [n],
                    "installed": installed,
                    "ready": !locked,
                    "locked": locked,
                    "pending": status==Some("pending"),
                    "inference": inference
                }),
            );
        }
        for (n, s) in &c.skills {
            if !s.audience.contains(&u.role)
                || !c.approved(u, &s.sources)
                || !s.sources.iter().all(|key| {
                    apps.get(&format!("connector:{key}"))
                        .is_some_and(|a| a["ready"] == true)
                })
            {
                continue;
            }
            let id = format!("skill:{n}");
            let ready = s.sources.iter().all(|key| enabled(&apps, key));
            let inference = s
                .sources
                .iter()
                .all(|key| apps[&format!("connector:{key}")]["inference"] == true);
            let installed = ready && prefs.get(&id) == Some(&true);
            apps.insert(
                id.clone(),
                json!({
                    "id": id,
                    "name": n,
                    "kind": "skill",
                    "owner": s.owner,
                    "description": s.description,
                    "sources": s.sources,
                    "instruction": s.instruction,
                    "installed": installed,
                    "ready": ready,
                    "inference": inference
                }),
            );
        }
        Ok(apps)
    }
}
