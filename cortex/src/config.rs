use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    pub sources: IndexMap<String, Source>,
    #[serde(default)]
    pub skills: IndexMap<String, Skill>,
    #[serde(default)]
    pub knowledge: IndexMap<String, Asset>,
    #[serde(default)]
    pub featured: Vec<String>,
    #[serde(default)]
    pub combinations: HashMap<String, Vec<Vec<String>>>,
    #[serde(default)]
    pub model: Model,
    pub entra: Option<Entra>,
    #[serde(default = "sales")]
    pub role: String,
    #[serde(default)]
    pub operator_admin: bool,
    #[serde(default)]
    pub scheduler: bool,
}

fn sales() -> String {
    "sales".into()
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Entra {
    pub tenant: String,
    pub client: String,
    pub audience: String,
    pub users: HashMap<String, User>,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct User {
    #[serde(skip)]
    pub principal: String,
    pub role: String,
    #[serde(default)]
    pub credentials: HashMap<String, String>,
    #[serde(default)]
    pub admin: bool,
}

#[derive(Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Model {
    pub provider: String,
    pub model: String,
    pub port: u16,
    pub resource: String,
    pub credential_env: String,
    pub timeout: f64,
}

impl Default for Model {
    fn default() -> Self {
        Self {
            provider: "off".into(),
            model: String::new(),
            port: 11434,
            resource: String::new(),
            credential_env: "CORTEX_AZURE_TOKEN".into(),
            timeout: 25.0,
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Source {
    pub kind: String,
    pub audience: Vec<String>,
    pub domain: String,
    #[serde(default)]
    pub inference: Vec<String>,
    #[serde(default)]
    pub owner: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub endpoint: String,
    #[serde(default)]
    pub credential_env: String,
    #[serde(default)]
    pub warehouse: String,
    #[serde(default)]
    pub dataset: String,
    #[serde(default)]
    pub statement: String,
    #[serde(default)]
    pub approval_required: bool,
    #[serde(default = "enabled")]
    pub installed_by_default: bool,
    #[serde(default = "example")]
    pub titles: Vec<String>,
    #[serde(default = "bearer")]
    pub scheme: String,
    #[serde(default = "timeout")]
    pub timeout: f64,
}

fn enabled() -> bool {
    true
}

fn bearer() -> String {
    "Bearer".into()
}

fn timeout() -> f64 {
    6.
}

fn example() -> Vec<String> {
    vec!["Northwind · Renewal review".into()]
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Skill {
    pub owner: String,
    pub description: String,
    pub instruction: String,
    pub audience: Vec<String>,
    pub sources: Vec<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Asset {
    pub source: String,
    pub kind: String,
    pub owner: String,
    pub body: String,
}

pub fn identifier(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
}

fn env_name(s: &str) -> bool {
    !s.is_empty()
        && s.bytes()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == b'_')
}

pub fn unique(names: &[String]) -> bool {
    (1..=8).contains(&names.len()) && names.iter().collect::<HashSet<_>>().len() == names.len()
}

pub fn same(a: &[String], b: &[String]) -> bool {
    a.len() == b.len() && a.iter().all(|s| b.contains(s))
}

impl Config {
    pub fn load(raw: &str, shared: bool) -> Result<Self, &'static str> {
        let c: Config = toml::from_str(raw).map_err(|_| "Invalid Cortex TOML")?;
        if shared && c.entra.is_none() {
            return Err("Shared mode requires Entra");
        }
        if let Some(e) = &c.entra
            && (c.scheduler
                || !identifier(&e.tenant)
                || e.client.is_empty()
                || e.audience.is_empty()
                || e.users
                    .values()
                    .any(|u| u.credentials.values().any(|v| !env_name(v))))
        {
            return Err("Invalid Entra settings or shared scheduler");
        }
        let m = &c.model;
        if !matches!(m.provider.as_str(), "local" | "azure" | "off")
            || (m.provider != "off" && m.model.is_empty())
            || (m.provider == "azure" && !identifier(&m.resource))
            || m.port == 0
            || !env_name(&m.credential_env)
            || !(m.timeout > 0. && m.timeout <= 120.)
        {
            return Err("Invalid model settings");
        }
        let endpoint =
            regex::Regex::new(r"^https://[a-z0-9.-]+(:[0-9]+)?(/[a-zA-Z0-9_-]+)*$").unwrap();
        for (n, s) in &c.sources {
            if n.trim().is_empty()
                || !matches!(s.scheme.as_str(), "Basic" | "Bearer")
                || !(s.timeout > 0. && s.timeout <= 30.)
                || (!s.credential_env.is_empty() && !env_name(&s.credential_env))
                || s.inference
                    .iter()
                    .any(|v| !matches!(v.as_str(), "local" | "azure"))
            {
                return Err("Invalid source settings");
            }
            if s.kind == "sample" {
                continue;
            }
            if !endpoint.is_match(&s.endpoint) || reqwest::Url::parse(&s.endpoint).is_err() {
                return Err("Register an HTTPS endpoint");
            }
            let sql = s.statement.to_ascii_uppercase();
            match s.kind.as_str() {
                "plugin" | "outlook" | "jira" | "salesforce" | "dynamics" | "confluence" => {}
                "databricks"
                    if identifier(&s.warehouse)
                        && sql.starts_with("SELECT ")
                        && !sql.contains(';')
                        && s.statement.contains(":term") => {}
                "powerbi" if identifier(&s.dataset) && sql.starts_with("EVALUATE ") => {}
                _ => return Err("Invalid adapter or statement"),
            }
        }
        let valid =
            |names: &[String]| unique(names) && names.iter().all(|s| c.sources.contains_key(s));
        if c.knowledge.values().any(|a| {
            !c.sources.contains_key(&a.source)
                || !matches!(a.kind.as_str(), "Dataset" | "Guide" | "Metric" | "Report")
        }) || c
            .skills
            .values()
            .any(|s| !valid(&s.sources) || !(1..=400).contains(&s.instruction.chars().count()))
            || c.combinations.values().flatten().any(|v| !valid(v))
        {
            return Err("Invalid asset, skill or combination");
        }
        if c.featured
            .iter()
            .any(|name| !c.knowledge.contains_key(name))
        {
            return Err("Unknown featured asset");
        }
        Ok(c)
    }
    pub fn operator(&self) -> User {
        User {
            principal: "standalone".into(),
            admin: self.operator_admin,
            role: self.role.clone(),
            credentials: self
                .sources
                .iter()
                .map(|(n, s)| (n.clone(), s.credential_env.clone()))
                .collect(),
        }
    }
    pub fn groups(&self, u: &User) -> &[Vec<String>] {
        self.combinations
            .get(&u.role)
            .map(Vec::as_slice)
            .unwrap_or_default()
    }
    pub fn approved(&self, u: &User, n: &[String]) -> bool {
        unique(n) && (n.len() == 1 || self.groups(u).iter().any(|g| same(g, n)))
    }
}
