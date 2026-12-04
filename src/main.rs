mod config;
mod data;

use anyhow::{Context, Result, ensure};
use clap::{Parser, Subcommand};
use config::Config;
use data::{
    discovery,
    rpc::Rpc,
    snapshot::{self, Snapshot},
};
use serde_json::json;
use std::{env, fs, num::NonZeroUsize, path::PathBuf, time::Instant};

#[derive(Parser)]
#[command(about = "Read Ethereum V2 pools at a single canonical block")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Capture factory pairs, ranked by their estimated liquidity in WETH.
    Snapshot {
        /// Ethereum block number. Defaults to the latest finalized block.
        #[arg(long)]
        block: Option<u64>,
        /// Maximum number of ranked pools to save.
        #[arg(long, default_value = "300")]
        pools: NonZeroUsize,
        /// Factory indices to examine per exchange, starting at zero.
        #[arg(long, default_value = "1000", conflicts_with = "all_pairs")]
        per_factory: Option<NonZeroUsize>,
        /// Examine every registered pair at each factory before ranking.
        #[arg(long)]
        all_pairs: bool,
        #[arg(long, default_value = "config.toml")]
        config: PathBuf,
        #[arg(long, default_value = "data")]
        output: PathBuf,
    },
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let Command::Snapshot {
        block,
        pools,
        per_factory,
        all_pairs,
        config,
        output,
    } = Cli::parse().command;
    let cfg: Config = toml::from_str(&fs::read_to_string(config).context("read config")?)?;
    ensure!(!cfg.exchanges.is_empty(), "configure at least one exchange");
    let url = env::var("RPC_URL").context("set RPC_URL to an Ethereum mainnet HTTP endpoint")?;
    let mut rpc = Rpc::new(&url, cfg.multicall)?;
    let start = Instant::now();
    rpc.check_chain().await?;
    let (number, hash) = rpc.header(block).await?;
    let limit = if all_pairs {
        None
    } else {
        per_factory.map(|n| n.get() as u64)
    };
    let (candidates, mut coverage) = discovery::discover(&mut rpc, &cfg, hash, limit).await?;
    let selected = discovery::rank(candidates, cfg.weth, pools.get(), &mut coverage);
    let decimals = discovery::decimals(&mut rpc, &selected, hash).await?;
    ensure!(
        rpc.header(Some(number)).await?.1 == hash,
        "block hash changed during capture"
    );
    let summary = json!({
        "version":1,"chain_id":1,"block":number,"block_hash":hash,"requested_pools":pools,
        "max_candidates_per_factory":limit,"coverage":coverage,"saved_pools":selected.len(),
        "tokens":decimals.len(),"missing_decimals":decimals.values().filter(|v| v.is_none()).count(),
        "rpc_requests":rpc.requests,"rpc_ms":rpc.elapsed.as_millis(),"capture_ms":start.elapsed().as_millis(),
        "ranking":"WETH-side depth for WETH pairs, otherwise the smaller side valued via the sample's deepest direct WETH pools"
    });
    let snapshot = Snapshot {
        version: 1,
        chain_id: 1,
        block: number,
        hash,
        exchanges: cfg.exchanges,
        coverage,
        decimals,
        pools: selected,
    };
    let path = snapshot::save(&snapshot, &serde_json::to_vec_pretty(&summary)?, &output)?;
    println!(
        "{} pools, {} RPC requests in {} ms. {}",
        snapshot.pools.len(),
        rpc.requests,
        rpc.elapsed.as_millis(),
        path.display()
    );
    Ok(())
}
