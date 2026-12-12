use axum::Router;
use clap::{Parser, Subcommand};
use std::{net::Ipv4Addr, path::PathBuf};

#[derive(Parser)]
#[command(version, about = "Cortex — read-only workspace and trade review")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Start Iris. Shared mode requires a mapped Entra identity.
    Serve {
        #[arg(long)]
        config: Option<PathBuf>,
        #[arg(long)]
        shared: bool,
        #[arg(long, default_value_t = 8766)]
        port: u16,
        #[arg(long, default_value = ":memory:")]
        library: String,
        #[arg(long, default_value = "runs/cortex.withdrawn")]
        withdraw: PathBuf,
    },
    /// Start the local synthetic two-week review.
    Trade {
        #[arg(long, default_value_t = 8765)]
        port: u16,
        #[command(flatten)]
        options: cortex::trade::Options,
    },
    /// Verify English and French responses against a running local director review.
    Smoke {
        #[arg(long, default_value_t = 8765)]
        port: u16,
    },
    /// Compare serial and concurrent retrieval against four synthetic 40 ms vendors.
    Benchmark {
        #[arg(long, default_value_t = 3)]
        seconds: u64,
    },
}

async fn serve(app: Router, port: u16, shared: bool) -> Result<(), &'static str> {
    let host = if shared {
        Ipv4Addr::UNSPECIFIED
    } else {
        Ipv4Addr::LOCALHOST
    };
    let listener = tokio::net::TcpListener::bind((host, port))
        .await
        .map_err(|_| "Unable to bind listener")?;
    let addr = listener
        .local_addr()
        .map_err(|_| "Missing listener address")?;
    eprintln!("Cortex listening on {addr}");
    let app = app.layer(tower::limit::ConcurrencyLimitLayer::new(100));
    axum::serve(listener, app)
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await
        .map_err(|_| "Server error")
}

#[tokio::main]
async fn main() -> Result<(), &'static str> {
    match Cli::parse().command {
        Command::Serve {
            config,
            shared,
            port,
            library,
            withdraw,
        } => {
            let raw = match config {
                Some(file) => {
                    std::fs::read_to_string(file).map_err(|_| "Cannot read configuration")?
                }
                None => std::env::var("CORTEX_CONFIG")
                    .map_err(|_| "Provide --config or CORTEX_CONFIG")?,
            };
            serve(
                cortex::workspace(&raw, &library, withdraw, shared)?,
                port,
                shared,
            )
            .await
        }
        Command::Trade { options, port } => {
            serve(cortex::trade::router(options)?, port, false).await
        }
        Command::Smoke { port } => cortex::checks::smoke(port).await,
        Command::Benchmark { seconds } => cortex::checks::benchmark(seconds).await,
    }
}
