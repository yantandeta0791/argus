use crate::{config::Entra, http::Network, *};
use jsonwebtoken::{Algorithm, DecodingKey, Validation, decode, decode_header, jwk::JwkSet};
use serde::Deserialize;
use std::time::{Duration, Instant};

#[derive(Deserialize)]
struct Claims {
    tid: String,
    azp: String,
    oid: String,
    scp: String,
    iat: i64,
    nbf: i64,
    exp: i64,
}

pub type KeyCache = Arc<tokio::sync::Mutex<Option<(Instant, JwkSet)>>>;
pub async fn subject(net: &Network, cache: &KeyCache, e: &Entra, header: &str) -> Result<User> {
    let (scheme, token) = header.split_once(' ').ok_or(LOGIN)?;
    if !scheme.eq_ignore_ascii_case("bearer") || token.len() > 16384 {
        return Err(LOGIN);
    }
    let h = decode_header(token).map_err(|_| LOGIN)?;
    if h.alg != Algorithm::RS256 {
        return Err(LOGIN);
    }
    let kid = h.kid.ok_or(LOGIN)?;
    let mut keys = cache.lock().await;
    let refresh = keys.as_ref().is_none_or(|(start, set)| {
        start.elapsed() >= Duration::from_secs(300)
            || (start.elapsed() >= Duration::from_secs(15) && set.find(&kid).is_none())
    });
    if refresh {
        let url = format!(
            "https://login.microsoftonline.com/{}/discovery/v2.0/keys",
            e.tenant
        );
        let value = net
            .send(net.client.get(url).timeout(Duration::from_secs(5)))
            .await
            .ok_or(LOGIN)?;
        let set = serde_json::from_value(value).map_err(|_| LOGIN)?;
        *keys = Some((Instant::now(), set));
    }
    let jwk = keys.as_ref().and_then(|(_, s)| s.find(&kid)).ok_or(LOGIN)?;
    let key = DecodingKey::from_jwk(jwk).map_err(|_| LOGIN)?;
    drop(keys);
    let mut validation = Validation::new(Algorithm::RS256);
    validation.set_issuer(&[format!(
        "https://login.microsoftonline.com/{}/v2.0",
        e.tenant
    )]);
    validation.set_audience(&[&e.audience]);
    validation.set_required_spec_claims(&["iss", "aud", "exp", "nbf"]);
    validation.validate_nbf = true;
    validation.leeway = 0;
    let claims = decode::<Claims>(token, &key, &validation)
        .map_err(|_| LOGIN)?
        .claims;
    let now = chrono::Utc::now().timestamp();
    if claims.tid != e.tenant
        || claims.azp != e.client
        || !claims.scp.split_whitespace().any(|s| s == "Cortex.Read")
        || claims.iat > now
        || claims.exp <= now
        || claims.nbf > now
        || claims.oid.is_empty()
    {
        return Err(LOGIN);
    }
    let mut user = e.users.get(&claims.oid).cloned().ok_or(DENIED)?;
    user.principal = format!("{}:{}:{}", e.tenant, e.audience, claims.oid);
    Ok(user)
}
