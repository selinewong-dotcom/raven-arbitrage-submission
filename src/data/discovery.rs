use super::rpc::*;
use crate::config::Config;
use alloy::{
    primitives::{Address, B256, Bytes, U256},
    sol_types::SolCall,
};
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Serialize, Deserialize)]
pub(crate) struct Pool {
    pub address: Address,
    pub factory: Address,
    pub token0: Address,
    pub token1: Address,
    pub reserve0: U256,
    pub reserve1: U256,
}

#[derive(Default, Serialize, Deserialize)]
pub(crate) struct Coverage {
    pub factory_counts: BTreeMap<Address, u64>,
    pub examined: usize,
    pub unreadable: usize,
    pub empty: usize,
    pub unpriced: usize,
    pub ranked: usize,
}

fn decode<C: SolCall>(bytes: &Option<Bytes>) -> Option<C::Return> {
    C::abi_decode_returns_validate(bytes.as_ref()?).ok()
}

/// Enumerate factory indices and fetch both tokens and reserves at the pinned block.
pub(crate) async fn discover(
    rpc: &mut Rpc,
    cfg: &Config,
    block: B256,
    per_factory: Option<u64>,
) -> Result<(Vec<Pool>, Coverage)> {
    let calls = cfg
        .exchanges
        .iter()
        .map(|ex| read(ex.factory, allPairsLengthCall {}))
        .collect();
    let lengths = rpc.batch(calls, block).await?;
    let mut coverage = Coverage::default();
    let mut pools = Vec::new();
    for (exchange, result) in cfg.exchanges.iter().zip(lengths) {
        let count = decode::<allPairsLengthCall>(&result)
            .with_context(|| format!("unreadable pair count for {}", exchange.name))?;
        let count: u64 = count.try_into().context("factory count exceeds u64")?;
        coverage.factory_counts.insert(exchange.factory, count);
        let limit = per_factory.unwrap_or(count).min(count);
        for start in (0..limit).step_by(100) {
            let end = limit.min(start.saturating_add(100));
            let indices = (start..end)
                .map(|i| {
                    read(
                        exchange.factory,
                        allPairsCall {
                            index: U256::from(i),
                        },
                    )
                })
                .collect();
            let addresses = rpc.batch(indices, block).await?;
            let mut ids = Vec::new();
            let mut calls = Vec::new();
            for entry in addresses {
                let id = decode::<allPairsCall>(&entry).context("invalid factory pair address")?;
                ensure!(id != Address::ZERO, "factory returned a null pair address");
                ids.push(id);
                calls.extend([
                    read(id, token0Call {}),
                    read(id, token1Call {}),
                    read(id, getReservesCall {}),
                ]);
            }
            let replies = rpc.batch(calls, block).await?;
            for (address, fields) in ids.into_iter().zip(replies.as_chunks::<3>().0) {
                coverage.examined += 1;
                let (Some(token0), Some(token1), Some(reserves)) = (
                    decode::<token0Call>(&fields[0]),
                    decode::<token1Call>(&fields[1]),
                    decode::<getReservesCall>(&fields[2]),
                ) else {
                    coverage.unreadable += 1;
                    continue;
                };
                ensure!(
                    token0 != Address::ZERO && token0 < token1,
                    "invalid token order for {address}"
                );
                if reserves.r0.is_zero() || reserves.r1.is_zero() {
                    coverage.empty += 1;
                    continue;
                }
                pools.push(Pool {
                    address,
                    factory: exchange.factory,
                    token0,
                    token1,
                    reserve0: U256::from(reserves.r0),
                    reserve1: U256::from(reserves.r1),
                });
            }
        }
    }
    Ok((pools, coverage))
}

/// Keep the deepest priceable pools using WETH wei as the common unit.
pub(crate) fn rank(
    pools: Vec<Pool>,
    weth: Address,
    keep: usize,
    coverage: &mut Coverage,
) -> Vec<Pool> {
    // Use the deepest direct WETH market in this sample to price each token's raw units.
    let mut quotes = BTreeMap::<Address, (U256, U256)>::new();
    for p in &pools {
        let (token, numerator, denominator) = if p.token0 == weth {
            (p.token1, p.reserve0, p.reserve1)
        } else if p.token1 == weth {
            (p.token0, p.reserve1, p.reserve0)
        } else {
            continue;
        };
        let quote = quotes.entry(token).or_default();
        if numerator > quote.0 {
            *quote = (numerator, denominator);
        }
    }
    let value = |token, amount: U256| {
        let &(numerator, denominator) = quotes.get(&token)?;
        // Both reserve factors originate from uint112 fields, so their product fits in U256.
        Some(amount * numerator / denominator)
    };
    let mut ranked = Vec::new();
    for p in pools {
        let depth = if p.token0 == weth {
            Some(p.reserve0)
        } else if p.token1 == weth {
            Some(p.reserve1)
        } else {
            value(p.token0, p.reserve0)
                .zip(value(p.token1, p.reserve1))
                .map(|(a, b)| a.min(b))
        };
        if let Some(depth) = depth {
            ranked.push((depth, p));
        } else {
            coverage.unpriced += 1;
        }
    }
    coverage.ranked = ranked.len();
    ranked.sort_unstable_by(|(a, p), (b, q)| b.cmp(a).then(p.address.cmp(&q.address)));
    ranked
        .into_iter()
        .take(keep)
        .map(|(_, pool)| pool)
        .collect()
}

/// Read each retained token once. Missing decimals only affect display.
pub(crate) async fn decimals(
    rpc: &mut Rpc,
    pools: &[Pool],
    block: B256,
) -> Result<BTreeMap<Address, Option<u8>>> {
    let tokens: BTreeSet<_> = pools.iter().flat_map(|p| [p.token0, p.token1]).collect();
    let calls = tokens
        .iter()
        .map(|&token| read(token, decimalsCall {}))
        .collect();
    let replies = rpc.batch(calls, block).await?;
    Ok(tokens
        .into_iter()
        .zip(replies.iter().map(decode::<decimalsCall>))
        .collect())
}
