mod config;
mod data;

use alloy::primitives::Address;
use anyhow::{Context, Result, ensure};
use clap::{Args, Parser, Subcommand};
use config::Config;
use data::{
    catalog, discovery,
    rpc::Rpc,
    snapshot::{self, CaptureMethod, DiscoveryMetadata, RouteFocus, Snapshot},
};
use serde_json::json;
use std::{
    collections::BTreeSet,
    env, fs,
    io::{self, Write},
    num::NonZeroUsize,
    path::PathBuf,
    time::Instant,
};

#[derive(Parser)]
#[command(about = "Read Ethereum V2 pools at a single canonical block")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Capture factory pairs, ranked by their estimated liquidity in WETH.
    Snapshot(SnapshotArgs),
    /// Export a saved binary snapshot as solver-ready JSON on stdout.
    Export { snapshot: PathBuf },
}

#[derive(Args)]
struct SnapshotArgs {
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
    /// Refresh pool identities from a solver JSON catalog. Repeat to merge catalogs in order.
    #[arg(long, conflicts_with_all = ["all_pairs", "per_factory"])]
    catalog: Vec<PathBuf>,
    /// Keep pools on simple round trips through this starting token.
    #[arg(long)]
    start: Option<Address>,
    /// Maximum swaps on a focused round trip (default 3).
    #[arg(long, requires = "start", value_parser = clap::value_parser!(u8).range(2..=4))]
    max_hops: Option<u8>,
    #[arg(long, default_value = "config.toml")]
    config: PathBuf,
    #[arg(long, default_value = "data")]
    output: PathBuf,
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    match Cli::parse().command {
        Command::Snapshot(args) => capture(args).await,
        Command::Export { snapshot } => {
            let catalog = snapshot::export_catalog(&snapshot)?;
            let mut out = io::stdout().lock();
            serde_json::to_writer(&mut out, &catalog)?;
            writeln!(out)?;
            Ok(())
        }
    }
}

async fn capture(args: SnapshotArgs) -> Result<()> {
    let SnapshotArgs {
        block,
        pools,
        per_factory,
        all_pairs,
        catalog: catalogs,
        start,
        max_hops,
        config,
        output,
    } = args;
    ensure!(
        start != Some(Address::ZERO),
        "start token must be a nonzero address"
    );
    let focus = start.map(|token| (token, max_hops.unwrap_or(3)));
    let cfg: Config = toml::from_str(&fs::read_to_string(config).context("read config")?)?;
    ensure!(!cfg.exchanges.is_empty(), "configure at least one exchange");
    let mut factories = BTreeSet::new();
    let mut venues = BTreeSet::new();
    for exchange in &cfg.exchanges {
        ensure!(
            factories.insert(exchange.factory),
            "duplicate configured factory {}",
            exchange.factory
        );
        let dex = exchange.dex()?;
        ensure!(venues.insert(dex), "duplicate configured exchange {dex}");
    }
    let url = env::var("RPC_URL").context("set RPC_URL to an Ethereum mainnet HTTP endpoint")?;
    let mut rpc = Rpc::new(&url, cfg.multicall)?;
    let started = Instant::now();
    rpc.check_chain().await?;
    let (number, hash) = rpc.header(block).await?;
    let limit = if all_pairs || !catalogs.is_empty() {
        None
    } else {
        per_factory.map(|n| n.get() as u64)
    };
    let (selected, coverage, excluded, method) = if catalogs.is_empty() {
        let (candidates, mut coverage, excluded) =
            discovery::discover(&mut rpc, &cfg, hash, limit, focus).await?;
        let selected = discovery::rank(
            candidates,
            start.unwrap_or(cfg.weth),
            pools.get(),
            &mut coverage,
        );
        (selected, coverage, excluded, CaptureMethod::Factory)
    } else {
        let (selected, coverage, excluded) =
            catalog::refresh(&mut rpc, &cfg, hash, &catalogs, pools.get(), focus).await?;
        (selected, coverage, excluded, CaptureMethod::FixedCatalog)
    };
    let discovery = DiscoveryMetadata {
        method,
        route_focus: focus.map(|(start, max_hops)| RouteFocus { start, max_hops }),
        topology_excluded: excluded,
    };
    let decimals = discovery::decimals(&mut rpc, &selected, hash).await?;
    ensure!(
        rpc.header(Some(number)).await?.1 == hash,
        "block hash changed during capture"
    );
    let summary = json!({
        "version":2,"chain_id":1,"block":number,"block_hash":hash,"requested_pools":pools,
        "max_candidates_per_factory":limit,"coverage":coverage,"saved_pools":selected.len(),
        "tokens":decimals.len(),"missing_decimals":decimals.values().filter(|v| v.is_none()).count(),
        "rpc_requests":rpc.requests,"rpc_ms":rpc.elapsed.as_millis(),"capture_ms":started.elapsed().as_millis(),
        "discovery":discovery,
        "ranking_asset":catalogs.is_empty().then(|| start.unwrap_or(cfg.weth)),
        "ranking":if catalogs.is_empty() { "Direct depth in the ranking asset, otherwise the smaller side valued via the sample's deepest direct pools" } else { "Verified nonempty pools in input catalog order" }
    });
    let snapshot = Snapshot {
        version: 2,
        chain_id: 1,
        block: number,
        hash,
        exchanges: cfg.exchanges,
        coverage,
        decimals,
        pools: selected,
    };
    let path = snapshot::save(
        &snapshot,
        &discovery,
        &serde_json::to_vec_pretty(&summary)?,
        &output,
    )?;
    println!(
        "{} pools, {} RPC requests in {} ms. {}",
        snapshot.pools.len(),
        rpc.requests,
        rpc.elapsed.as_millis(),
        path.display()
    );
    Ok(())
}
