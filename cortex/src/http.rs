use crate::*;
use futures::future::BoxFuture;
use reqwest::{Client, RequestBuilder};
use std::time::Duration;

pub type Handler = Arc<dyn Fn(reqwest::Request) -> BoxFuture<'static, Option<Value>> + Send + Sync>;
#[derive(Clone)]
pub struct Network {
    pub keys: crate::identity::KeyCache,
    pub client: Client,
    pub slots: Arc<tokio::sync::Semaphore>,
    pub handler: Option<Handler>,
    pub secret: fn(&str) -> Option<String>,
}

impl Network {
    pub fn new() -> Result<Self> {
        let client = Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .connect_timeout(Duration::from_secs(5))
            .timeout(Duration::from_secs(120))
            .build()
            .map_err(|_| UNAVAILABLE)?;
        Ok(Self {
            keys: Default::default(),
            client,
            slots: Arc::new(tokio::sync::Semaphore::new(16)),
            handler: None,
            secret: |name| std::env::var(name).ok().filter(|s| !s.is_empty()),
        })
    }
    pub async fn send(&self, b: RequestBuilder) -> Option<Value> {
        let request = b.build().ok()?;
        if let Some(h) = &self.handler {
            return h(request).await;
        }
        let mut r = self.client.execute(request).await.ok()?;
        if !r.status().is_success() {
            return None;
        }
        let mut buf = Vec::new();
        while let Some(part) = r.chunk().await.ok()? {
            if buf.len() + part.len() > 1_000_000 {
                return None;
            }
            buf.extend(part)
        }
        serde_json::from_slice(&buf).ok()
    }
}
