use super::discovery::{Coverage, Pool};
use crate::config::Exchange;
use alloy::primitives::{Address, B256};
use anyhow::{Context, Result, bail, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
};

#[derive(Serialize, Deserialize)]
pub(crate) struct Snapshot {
    pub version: u8,
    pub chain_id: u64,
    pub block: u64,
    pub hash: B256,
    pub exchanges: Vec<Exchange>,
    pub coverage: Coverage,
    pub decimals: BTreeMap<Address, Option<u8>>,
    pub pools: Vec<Pool>,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum CaptureMethod {
    Factory,
    FixedCatalog,
}

#[derive(Serialize, Deserialize)]
pub(crate) struct RouteFocus {
    pub start: Address,
    pub max_hops: u8,
}

#[derive(Serialize, Deserialize)]
pub(crate) struct DiscoveryMetadata {
    pub method: CaptureMethod,
    pub route_focus: Option<RouteFocus>,
    pub topology_excluded: usize,
}

fn decode(bytes: &[u8]) -> Result<(Snapshot, Option<DiscoveryMetadata>)> {
    let (snapshot, tail): (Snapshot, _) =
        postcard::take_from_bytes(bytes).context("decode binary snapshot")?;
    // Version 2 appends the discovery details after the original snapshot fields.
    let (discovery, rest) = match snapshot.version {
        1 => (None, tail),
        2 => {
            let (metadata, rest) =
                postcard::take_from_bytes(tail).context("decode discovery metadata")?;
            (Some(metadata), rest)
        }
        version => bail!("unsupported snapshot version {version}"),
    };
    ensure!(rest.is_empty(), "unexpected trailing snapshot data");
    ensure!(
        snapshot.chain_id == 1,
        "expected an Ethereum mainnet snapshot"
    );
    Ok((snapshot, discovery))
}

/// Convert a saved block to the version 1 JSON catalog consumed by the solver.
pub(crate) fn export_catalog(path: &Path) -> Result<Value> {
    let bytes = fs::read(path).with_context(|| format!("read snapshot {}", path.display()))?;
    let (snapshot, discovery) = decode(&bytes)?;
    let mut rows = Vec::with_capacity(snapshot.pools.len());
    for pool in snapshot.pools {
        let exchange = snapshot
            .exchanges
            .iter()
            .find(|ex| ex.factory == pool.factory)
            .with_context(|| format!("unknown pool factory {}", pool.factory))?;
        let dex = exchange.dex()?;
        rows.push(json!({
            "pool_id": pool.address, "token0": pool.token0, "token1": pool.token1,
            "reserve0": pool.reserve0.to_string(), "reserve1": pool.reserve1.to_string(),
            "dex": dex, "fee_bps": 30
        }));
    }
    let mut catalog = json!({
        "schema_version": 1, "chain_id": snapshot.chain_id, "block_number": snapshot.block,
        "block_hash": snapshot.hash, "source": if discovery.is_some() { "raven-snapshot" } else { "Rust M1 snapshot" },
        "pools": rows
    });
    if let Some(metadata) = discovery {
        catalog["discovery"] = serde_json::to_value(metadata)?;
    }
    Ok(catalog)
}

/// Publish a block snapshot and its JSON summary after checking the binary round trip.
pub(crate) fn save(
    snapshot: &Snapshot,
    discovery: &DiscoveryMetadata,
    summary: &[u8],
    dir: &Path,
) -> Result<PathBuf> {
    fs::create_dir_all(dir)?;
    let base = format!("snapshot_{}", snapshot.block);
    let path = dir.join(format!("{base}.bin"));
    let summary_path = dir.join(format!("{base}.json"));
    let staging = dir.join(format!(".{base}.{}", std::process::id()));
    fs::create_dir(&staging).context("cannot stage snapshot")?;
    let result = (|| -> Result<()> {
        let bytes = postcard::to_allocvec(&(snapshot, discovery))?;
        // Decode before publishing so format incompatibilities are caught at capture time.
        decode(&bytes)?;
        let binary = staging.join("pools.bin");
        let metadata = staging.join("summary.json");
        fs::write(&binary, bytes)?;
        fs::write(&metadata, summary)?;
        // Hard links publish complete files without replacing a previous capture.
        fs::hard_link(&metadata, &summary_path)
            .context("cannot publish summary (already captured?)")?;
        if let Err(err) = fs::hard_link(&binary, &path) {
            fs::remove_file(&summary_path)?;
            return Err(err.into());
        }
        Ok(())
    })();
    let cleanup = fs::remove_dir_all(&staging);
    result?;
    cleanup?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::data::rpc::getReservesCall;
    use alloy::{
        primitives::{Bytes, U256},
        sol_types::SolCall,
    };
    use std::collections::BTreeSet;

    #[test]
    fn focused_empty_market_survives_saving_and_export() -> Result<()> {
        let mut saved: Snapshot =
            postcard::from_bytes(include_bytes!("../../data/snapshot_26553531.bin"))?;
        saved.version = 2;
        saved.pools.clear();
        let token: Address = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2".parse()?;
        let metadata = DiscoveryMetadata {
            method: CaptureMethod::FixedCatalog,
            route_focus: Some(RouteFocus {
                start: token,
                max_hops: 3,
            }),
            topology_excluded: 17,
        };
        let nonce = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)?
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("raven-export-{}-{nonce}", std::process::id()));
        fs::create_dir(&dir)?;
        let result = save(&saved, &metadata, b"{}", &dir).and_then(|path| export_catalog(&path));
        fs::remove_dir_all(&dir)?;
        let catalog = result?;
        assert_eq!(catalog["pools"], json!([]));
        assert_eq!(catalog["block_number"], saved.block);
        assert_eq!(
            catalog["discovery"],
            json!({
                "method": "fixed_catalog", "route_focus": {"start": token, "max_hops": 3},
                "topology_excluded": 17
            })
        );
        Ok(())
    }

    #[test]
    fn decoder_rejects_unknown_versions_and_trailing_data() -> Result<()> {
        let bytes = include_bytes!("../../data/snapshot_26553531.bin");
        let mut bad = bytes.to_vec();
        bad.push(0);
        assert!(decode(&bad).is_err());
        let mut unknown: Snapshot = postcard::from_bytes(bytes)?;
        unknown.version = 7;
        assert!(decode(&postcard::to_allocvec(&unknown)?).is_err());
        Ok(())
    }

    #[test]
    fn published_snapshot_matches_recorded_block_and_reserves() -> Result<()> {
        let saved: Snapshot =
            postcard::from_bytes(include_bytes!("../../data/snapshot_26553531.bin"))?;
        let fixture: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/multicall_response.json"))?;
        assert_eq!(saved.version, 1);
        assert_eq!(saved.chain_id, 1);
        assert_eq!(
            saved.block,
            fixture["block"].as_u64().context("missing block")?
        );
        assert_eq!(
            saved.hash,
            serde_json::from_value::<B256>(fixture["params"][1]["blockHash"].clone())?
        );
        assert_eq!(saved.pools.len(), 300);
        let mut unique = BTreeSet::new();
        for p in &saved.pools {
            assert!(unique.insert(p.address));
            assert!(
                saved.decimals.contains_key(&p.token0) && saved.decimals.contains_key(&p.token1)
            );
        }
        let pair: Address = "0xb4e16d0168e52d35cacd2c6185b44281ec28c9dc".parse()?;
        let pool = saved
            .pools
            .iter()
            .find(|p| p.address == pair)
            .context("USDC/WETH absent")?;
        let bytes: Bytes = serde_json::from_value(fixture["direct"][2].clone())?;
        let onchain = getReservesCall::abi_decode_returns_validate(&bytes)?;
        assert_eq!(pool.reserve0, U256::from(onchain.r0));
        assert_eq!(pool.reserve1, U256::from(onchain.r1));
        Ok(())
    }
}
