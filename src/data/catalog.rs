//! Refresh a fixed pool universe in the order of previously exported catalogs.
use super::{
    discovery::{Candidate, Coverage, Pool, apply_focus, read_reserves},
    rpc::{Rpc, getPairCall, read},
};
use crate::config::Config;
use alloy::{
    primitives::{Address, B256, Bytes},
    sol_types::SolCall,
};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use std::{collections::BTreeMap, fs::File, io::BufReader, path::PathBuf};

#[derive(Deserialize)]
struct Catalog {
    schema_version: u8,
    chain_id: u64,
    kind: Option<String>,
    source: String,
    #[serde(rename = "block_hash")]
    _block_hash: B256,
    pools: Vec<CatalogPair>,
}

#[derive(Deserialize)]
struct CatalogPair {
    pool_id: Address,
    token0: Address,
    token1: Address,
    dex: String,
}

fn candidates(paths: &[PathBuf], cfg: &Config) -> Result<Vec<Candidate>> {
    let mut factories = BTreeMap::new();
    for exchange in &cfg.exchanges {
        factories.insert(exchange.dex()?, exchange.factory);
    }
    let mut seen = BTreeMap::new();
    let mut result = Vec::new();
    for path in paths {
        let file = File::open(path).with_context(|| format!("open catalog {}", path.display()))?;
        let catalog: Catalog = serde_json::from_reader(BufReader::new(file))
            .with_context(|| format!("read catalog {}", path.display()))?;
        ensure!(
            catalog.schema_version == 1
                && catalog.chain_id == 1
                && matches!(catalog.kind.as_deref(), None | Some("ethereum_mainnet"))
                && !catalog.source.trim().is_empty(),
            "expected a version 1 Ethereum mainnet catalog: {}",
            path.display()
        );
        for row in catalog.pools {
            // Only identities are carried forward. Prior reserves and fees never price a new block.
            let (token0, token1) = (row.token0.min(row.token1), row.token0.max(row.token1));
            ensure!(
                row.pool_id != Address::ZERO && token0 != Address::ZERO && token0 < token1,
                "invalid catalog pair {}",
                row.pool_id
            );
            let factory = *factories
                .get(row.dex.as_str())
                .with_context(|| format!("unknown catalog exchange {}", row.dex))?;
            let candidate = Candidate {
                address: row.pool_id,
                factory,
                token0,
                token1,
            };
            match seen.insert(row.pool_id, candidate) {
                Some(previous) => ensure!(
                    previous == candidate,
                    "conflicting catalog identities for {}",
                    row.pool_id
                ),
                None => result.push(candidate),
            }
        }
    }
    Ok(result)
}

fn confirmed_pairs(
    pairs: &[Candidate],
    replies: &[Option<Bytes>],
    coverage: &mut Coverage,
) -> Vec<Candidate> {
    let mut confirmed = Vec::new();
    for (pair, reply) in pairs.iter().zip(replies) {
        coverage.examined += 1;
        let registered = reply
            .as_ref()
            .and_then(|raw| getPairCall::abi_decode_returns_validate(raw).ok());
        if registered == Some(pair.address) {
            confirmed.push(*pair);
        } else {
            coverage.unreadable += 1;
        }
    }
    confirmed
}

/// Verify each claimed factory pair at the new block before requesting its reserves.
pub(crate) async fn refresh(
    rpc: &mut Rpc,
    cfg: &Config,
    block: B256,
    paths: &[PathBuf],
    limit: usize,
    focus: Option<(Address, u8)>,
) -> Result<(Vec<Pool>, Coverage, usize)> {
    ensure!(limit > 0, "pool limit must be positive");
    let mut candidates = candidates(paths, cfg)?;
    let before_focus = candidates.len();
    if let Some((start, hops)) = focus {
        apply_focus(&mut candidates, start, hops);
    }
    let excluded = before_focus - candidates.len();
    let mut coverage = Coverage::default();
    let mut selected = Vec::new();
    let mut remaining = candidates.as_slice();
    while !remaining.is_empty() && selected.len() < limit {
        let count = remaining.len().min(limit - selected.len()).min(100);
        let (batch, rest) = remaining.split_at(count);
        let checks = batch
            .iter()
            .map(|pair| {
                read(
                    pair.factory,
                    getPairCall {
                        tokenA: pair.token0,
                        tokenB: pair.token1,
                    },
                )
            })
            .collect();
        let replies = rpc.batch(checks, block).await?;
        let confirmed = confirmed_pairs(batch, &replies, &mut coverage);
        selected.extend(read_reserves(rpc, block, &confirmed, &mut coverage).await?);
        remaining = rest;
    }
    ensure!(
        focus.is_some() || !selected.is_empty(),
        "no verified nonempty pools in the supplied catalog at this block"
    );
    Ok((selected, coverage, excluded))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saved_catalogs_merge_in_input_order() -> Result<()> {
        let cfg: Config = toml::from_str(include_str!("../../config.toml"))?;
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("data/replay");
        let a = root.join("catalog_26553531.json");
        let b = root.join("catalog_26553595.json");
        let expected = candidates(std::slice::from_ref(&a), &cfg)?;
        let source: Catalog = serde_json::from_reader(File::open(&a)?)?;
        assert_eq!(expected.len(), 300);
        assert!(
            expected
                .iter()
                .map(|p| p.address)
                .eq(source.pools.iter().map(|p| p.pool_id))
        );
        assert_eq!(candidates(&[a, b], &cfg)?, expected);
        Ok(())
    }

    #[test]
    fn confirms_only_the_address_registered_for_that_pair() {
        let address = Address::with_last_byte(9);
        let pair = Candidate {
            address,
            factory: Address::with_last_byte(3),
            token0: Address::with_last_byte(1),
            token1: Address::with_last_byte(2),
        };
        let packed = |addr| Some(Bytes::from(getPairCall::abi_encode_returns(&addr)));
        let replies = [
            packed(Address::ZERO),
            packed(Address::with_last_byte(8)),
            None,
            Some(Bytes::from_static(&[1])),
            packed(address),
        ];
        let mut coverage = Coverage::default();
        assert_eq!(
            confirmed_pairs(&[pair; 5], &replies, &mut coverage),
            vec![pair]
        );
        assert_eq!((coverage.examined, coverage.unreadable), (5, 4));
    }
}
