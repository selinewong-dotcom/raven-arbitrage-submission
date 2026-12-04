//! Benchmark adapter for the committed M1 snapshot. Uses the production Multicall reader.
#[allow(dead_code)]
#[path = "../src/config.rs"]
mod config;
#[allow(dead_code)]
#[path = "../src/data/mod.rs"]
mod data;

use alloy::{primitives::U256, sol_types::SolCall};
use anyhow::{Context, Result, bail, ensure};
use data::rpc::{Rpc, getReservesCall, read};
use data::snapshot::Snapshot;
use serde_json::json;
use std::{env, fs, time::Instant};

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let saved: Snapshot = postcard::from_bytes(&fs::read(
        env::var("RAVEN_SNAPSHOT").unwrap_or_else(|_| "data/snapshot_26553531.bin".into()),
    )?)?;
    let cfg: config::Config = toml::from_str(&fs::read_to_string("config.toml")?)?;
    match env::args().nth(1).as_deref() {
        Some("catalog") => {
            let mut rows = Vec::new();
            for p in saved.pools {
                let exchange = saved
                    .exchanges
                    .iter()
                    .find(|ex| ex.factory == p.factory)
                    .context("unknown factory")?;
                let dex = match exchange.name.as_str() {
                    "Uniswap V2" => "uniswap_v2",
                    "SushiSwap V2" => "sushiswap",
                    name => bail!("unknown exchange {name}"),
                };
                rows.push(json!({"pool_id":p.address,"token0":p.token0,"token1":p.token1,
                    "reserve0":p.reserve0.to_string(),"reserve1":p.reserve1.to_string(),"dex":dex,"fee_bps":30}));
            }
            println!(
                "{}",
                json!({"schema_version":1,"chain_id":saved.chain_id,"block_number":saved.block,
                "block_hash":saved.hash,"source":"Rust M1 snapshot","pools":rows})
            );
        }
        Some("refresh") => {
            let mut rpc = Rpc::new(&env::var("RPC_URL")?, cfg.multicall)?;
            let timer = Instant::now();
            let calls = saved
                .pools
                .iter()
                .map(|p| read(p.address, getReservesCall {}))
                .collect();
            let replies = rpc.batch(calls, saved.hash).await?;
            let reserves = replies
                .into_iter()
                .map(|reply| {
                    let raw = reply.context("getReserves reverted")?;
                    Ok(getReservesCall::abi_decode_returns_validate(&raw)?)
                })
                .collect::<Result<Vec<_>>>()?;
            let seconds = timer.elapsed().as_secs_f64();
            ensure!(
                reserves.len() == saved.pools.len(),
                "response count mismatch"
            );
            for (p, r) in saved.pools.iter().zip(reserves) {
                ensure!(
                    (p.reserve0, p.reserve1) == (U256::from(r.r0), U256::from(r.r1)),
                    "reserve mismatch at {}",
                    p.address
                );
            }
            println!(
                "{}",
                json!({"seconds":seconds,"requests":rpc.requests,"matched_pools":saved.pools.len()})
            );
        }
        _ => bail!("expected catalog or refresh"),
    }
    Ok(())
}
