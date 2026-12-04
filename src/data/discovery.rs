use super::rpc::*;
use crate::config::Config;
use alloy::{
    primitives::{Address, B256, Bytes, U256},
    sol_types::SolCall,
};
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Candidate {
    pub address: Address,
    pub factory: Address,
    pub token0: Address,
    pub token1: Address,
}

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

/// Keep the union of all simple, pool-distinct cycles rooted at start, in catalog order.
pub(crate) fn apply_focus(candidates: &mut Vec<Candidate>, start: Address, max_hops: u8) {
    let mut spokes = HashMap::<Address, usize>::new();
    for pair in candidates.iter() {
        if pair.token0 == start || pair.token1 == start {
            let other = if pair.token0 == start {
                pair.token1
            } else {
                pair.token0
            };
            *spokes.entry(other).or_default() += 1;
        }
    }
    // S-A-S requires two different pools. Parallel edges count separately here.
    let mut endpoints: HashSet<Address> = spokes
        .iter()
        .filter_map(|(&token, &count)| (count >= 2).then_some(token))
        .collect();
    let mut neighbours = HashMap::<Address, HashSet<Address>>::new();
    if max_hops == 4 {
        for pair in candidates
            .iter()
            .filter(|p| p.token0 != start && p.token1 != start)
        {
            for (outer, middle) in [(pair.token0, pair.token1), (pair.token1, pair.token0)] {
                if spokes.contains_key(&outer) {
                    neighbours.entry(middle).or_default().insert(outer);
                }
            }
        }
    }
    let mut inner_pools = HashSet::new();
    if max_hops >= 3 {
        for pair in candidates
            .iter()
            .filter(|p| p.token0 != start && p.token1 != start)
        {
            let (a, b) = (pair.token0, pair.token1);
            if spokes.contains_key(&a) && spokes.contains_key(&b) {
                endpoints.extend([a, b]);
                inner_pools.insert(pair.address);
            }
            // In S-A-B-C-S, the middle token B must have two distinct spoke neighbours.
            if max_hops == 4 {
                for (outer, middle) in [(a, b), (b, a)] {
                    if spokes.contains_key(&outer) && neighbours[&middle].len() >= 2 {
                        endpoints.insert(outer);
                        inner_pools.insert(pair.address);
                    }
                }
            }
        }
    }
    candidates.retain(|pair| {
        inner_pools.contains(&pair.address)
            || (pair.token0 == start && endpoints.contains(&pair.token1))
            || (pair.token1 == start && endpoints.contains(&pair.token0))
    });
}

fn record_reserves(
    pair: Candidate,
    reply: &Option<Bytes>,
    pools: &mut Vec<Pool>,
    coverage: &mut Coverage,
) {
    let Some(reserves) = decode::<getReservesCall>(reply) else {
        coverage.unreadable += 1;
        return;
    };
    if reserves.r0.is_zero() || reserves.r1.is_zero() {
        coverage.empty += 1;
        return;
    }
    pools.push(Pool {
        address: pair.address,
        factory: pair.factory,
        token0: pair.token0,
        token1: pair.token1,
        reserve0: U256::from(reserves.r0),
        reserve1: U256::from(reserves.r1),
    });
}

pub(crate) async fn read_reserves(
    rpc: &mut Rpc,
    block: B256,
    candidates: &[Candidate],
    coverage: &mut Coverage,
) -> Result<Vec<Pool>> {
    let mut pools = Vec::new();
    for chunk in candidates.chunks(100) {
        let calls = chunk
            .iter()
            .map(|pair| read(pair.address, getReservesCall {}))
            .collect();
        for (&pair, reply) in chunk.iter().zip(rpc.batch(calls, block).await?) {
            record_reserves(pair, &reply, &mut pools, coverage);
        }
    }
    Ok(pools)
}

/// Enumerate factory pairs at a pinned block. Focused capture defers reserves
/// until the token identities from every configured exchange are available.
pub(crate) async fn discover(
    rpc: &mut Rpc,
    cfg: &Config,
    block: B256,
    per_factory: Option<u64>,
    focus: Option<(Address, u8)>,
) -> Result<(Vec<Pool>, Coverage, usize)> {
    let calls = cfg
        .exchanges
        .iter()
        .map(|ex| read(ex.factory, allPairsLengthCall {}))
        .collect();
    let lengths = rpc.batch(calls, block).await?;
    let mut coverage = Coverage::default();
    let mut pools = Vec::new();
    let mut candidates = Vec::new();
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
                calls.extend([read(id, token0Call {}), read(id, token1Call {})]);
                if focus.is_none() {
                    calls.push(read(id, getReservesCall {}));
                }
            }
            let replies = rpc.batch(calls, block).await?;
            let fields_per_pair = if focus.is_some() { 2 } else { 3 };
            for (address, fields) in ids.into_iter().zip(replies.chunks_exact(fields_per_pair)) {
                coverage.examined += 1;
                let (Some(token0), Some(token1)) = (
                    decode::<token0Call>(&fields[0]),
                    decode::<token1Call>(&fields[1]),
                ) else {
                    coverage.unreadable += 1;
                    continue;
                };
                ensure!(
                    token0 != Address::ZERO && token0 < token1,
                    "invalid token order for {address}"
                );
                let pair = Candidate {
                    address,
                    factory: exchange.factory,
                    token0,
                    token1,
                };
                if let Some(reply) = fields.get(2) {
                    record_reserves(pair, reply, &mut pools, &mut coverage);
                } else {
                    candidates.push(pair);
                }
            }
        }
    }
    let mut excluded = 0;
    if let Some((start, max_hops)) = focus {
        let before = candidates.len();
        apply_focus(&mut candidates, start, max_hops);
        excluded = before - candidates.len();
        pools = read_reserves(rpc, block, &candidates, &mut coverage).await?;
    }
    Ok((pools, coverage, excluded))
}

/// Keep the deepest priceable pools using the chosen base token's raw units.
pub(crate) fn rank(
    pools: Vec<Pool>,
    base_token: Address,
    keep: usize,
    coverage: &mut Coverage,
) -> Vec<Pool> {
    // Use the deepest direct base-token market to price each token's raw units.
    let mut quotes = BTreeMap::<Address, (U256, U256)>::new();
    for p in &pools {
        let (token, numerator, denominator) = if p.token0 == base_token {
            (p.token1, p.reserve0, p.reserve1)
        } else if p.token1 == base_token {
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
        let depth = if p.token0 == base_token {
            Some(p.reserve0)
        } else if p.token1 == base_token {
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

#[cfg(test)]
mod tests {
    use super::*;

    fn address(n: u8) -> Address {
        let mut bytes = [0u8; 20];
        bytes[19] = n;
        Address::from(bytes)
    }

    fn candidate(id: u8, a: u8, b: u8) -> Candidate {
        Candidate {
            address: address(id),
            factory: address(50),
            token0: address(a),
            token1: address(b),
        }
    }

    fn enumerate(
        pools: &[Candidate],
        max_hops: usize,
        tokens: &mut Vec<Address>,
        path: &mut Vec<Address>,
        eligible: &mut HashSet<Address>,
    ) {
        let current = *tokens.last().unwrap();
        for pair in pools {
            let next = if current == pair.token0 {
                pair.token1
            } else if current == pair.token1 {
                pair.token0
            } else {
                continue;
            };
            if path.contains(&pair.address) {
                continue;
            }
            path.push(pair.address);
            if next == tokens[0] {
                eligible.extend(path.iter().copied());
            } else if path.len() < max_hops && !tokens.contains(&next) {
                tokens.push(next);
                enumerate(pools, max_hops, tokens, path, eligible);
                tokens.pop();
            }
            path.pop();
        }
    }

    #[test]
    fn route_focus_matches_all_small_multigraphs_in_catalog_order() {
        let pairs = [(1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)];
        // Every pair among four tokens independently has zero, one or two pools.
        for mut code in 0..3usize.pow(6) {
            let mut pools = Vec::new();
            for (a, b) in pairs {
                for _ in 0..code % 3 {
                    pools.push(candidate(10 + pools.len() as u8, a, b));
                }
                code /= 3;
            }
            pools.reverse();
            for hops in 2..=4 {
                let mut eligible = HashSet::new();
                enumerate(
                    &pools,
                    hops,
                    &mut vec![address(1)],
                    &mut Vec::new(),
                    &mut eligible,
                );
                let expected: Vec<_> = pools
                    .iter()
                    .filter(|p| eligible.contains(&p.address))
                    .copied()
                    .collect();
                let mut selected = pools.clone();
                apply_focus(&mut selected, address(1), hops as u8);
                assert_eq!(selected, expected);
            }
        }
    }

    #[test]
    fn route_focus_excludes_cycles_beyond_the_hop_limit() {
        let mut pools = vec![
            candidate(10, 1, 2),
            candidate(11, 2, 3),
            candidate(12, 3, 4),
            candidate(13, 4, 5),
            candidate(14, 1, 5),
        ];
        apply_focus(&mut pools, address(1), 4);
        assert!(pools.is_empty());
    }
}
