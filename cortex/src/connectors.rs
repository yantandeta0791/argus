use crate::{config::Source, http::Network, *};
use std::time::Duration;

pub fn sql_rows(data: &Value) -> Option<&Vec<Value>> {
    let meta = &data["manifest"];
    let rows = data["result"]["data_array"].as_array()?;
    (data["status"]["state"] == "SUCCEEDED"
        && meta.get("truncated").is_none_or(|v| v == false)
        && meta["total_chunk_count"] == 1
        && meta["total_row_count"] == rows.len())
    .then_some(rows)
}

fn record(source: &str, id: &Value, title: &Value) -> Option<Value> {
    let id = if id.is_i64() || id.is_u64() {
        id.to_string()
    } else {
        id.as_str()?.chars().take(180).collect()
    };
    let title: String = title.as_str()?.chars().take(300).collect();
    if title.is_empty() || id.is_empty() {
        return None;
    }
    Some(json!({"source":source,"id":id,"title":title}))
}

fn parse(kind: &str, name: &str, term: &str, data: &Value) -> Option<Vec<Value>> {
    let (rows, key, title) = match kind {
        "jira" => (data["issues"].as_array()?, "key", "/fields/summary"),
        "outlook" => (data["value"].as_array()?, "id", "/subject"),
        "confluence" => (data["results"].as_array()?, "id", "/title"),
        "salesforce" => (data["records"].as_array()?, "Id", "/Name"),
        "dynamics" => (data["value"].as_array()?, "accountid", "/name"),
        "plugin" => (data["items"].as_array()?, "id", "/title"),
        "databricks" => {
            return sql_rows(data)?
                .iter()
                .map(|row| {
                    let [id, title] = row.as_array()?.as_slice() else {
                        return None;
                    };
                    record(name, id, title)
                })
                .collect();
        }
        "powerbi" => {
            let [result] = data["results"].as_array()?.as_slice() else {
                return None;
            };
            let [table] = result["tables"].as_array()?.as_slice() else {
                return None;
            };
            if [data, result, table]
                .iter()
                .any(|v| v.get("error").is_some())
            {
                return None;
            }
            let Some(rows) = table.get("rows") else {
                return Some(vec![]);
            };
            (rows.as_array()?, "[id]", "/[title]")
        }
        _ => return None,
    };
    let mut out = vec![];
    for row in rows {
        let label = row.pointer(title)?;
        if kind == "powerbi"
            && !label
                .as_str()?
                .to_lowercase()
                .contains(&term.to_lowercase())
        {
            continue;
        }
        out.push(record(name, &row[key], label)?)
    }
    Some(out)
}

pub async fn retrieve(
    net: &Network,
    name: &str,
    s: &Source,
    term: &str,
    env: Option<&String>,
) -> Option<Vec<Value>> {
    if s.kind == "sample" {
        let term = term.to_lowercase();
        return s
            .titles
            .iter()
            .enumerate()
            .filter(|(_, t)| t.to_lowercase().contains(&term))
            .take(5)
            .map(|(i, t)| record(name, &json!(i), &json!(t)))
            .collect();
    }
    let read = async {
        let _slot = net.slots.acquire().await.ok()?;
        let token = (net.secret)(env?)?;
        let get = |path: &str| net.client.get(format!("{}{path}", s.endpoint));
        let post = |path: &str| net.client.post(format!("{}{path}", s.endpoint));
        let req = match s.kind.as_str() {
            "jira" => get("/rest/api/3/search/jql").query(&json!({
                "jql": format!("summary ~ \"{term}\" ORDER BY updated DESC"),
                "fields": "summary",
                "maxResults": 5
            })),
            "outlook" => get("/v1.0/me/messages").query(&json!({
                "$search": format!("\"subject:{term}\""),
                "$select": "id,subject",
                "$top": 5
            })),
            "confluence" => get("/wiki/rest/api/content/search").query(&json!({
                "cql": format!("type=page AND title ~ \"{term}\""),
                "limit": 5
            })),
            "salesforce" => {
                let sql = format!(
                    "SELECT Id, Name FROM Account WHERE Name LIKE '%{term}%' ORDER BY Name LIMIT 5"
                );
                get("/services/data/v60.0/query").query(&[("q", sql)])
            }
            "dynamics" => get("/api/data/v9.2/accounts").query(&json!({
                "$filter": format!("contains(name,'{term}')"),
                "$select": "accountid,name",
                "$top": 5
            })),
            "plugin" => get("/v1/search").query(&json!({"term":term,"limit":5})),
            "databricks" => post("/api/2.0/sql/statements").json(&json!({
                "warehouse_id": s.warehouse,
                "statement": s.statement,
                "wait_timeout": "5s",
                "on_wait_timeout": "CANCEL",
                "parameters": [{"name":"term","type":"STRING","value":term}]
            })),
            "powerbi" => {
                let path = format!("/v1.0/myorg/datasets/{}/executeQueries", s.dataset);
                post(&path).json(&json!({"queries":[{"query":s.statement}]}))
            }
            _ => return None,
        };
        let data = net
            .send(
                req.header("authorization", format!("{} {token}", s.scheme))
                    .header("accept", "application/json"),
            )
            .await?;
        let mut hits = parse(&s.kind, name, term, &data)?;
        hits.truncate(5);
        Some(hits)
    };
    tokio::time::timeout(Duration::from_secs_f64(s.timeout), read)
        .await
        .ok()
        .flatten()
}
