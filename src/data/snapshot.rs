use super::discovery::{Coverage, Pool};
use crate::config::Exchange;
use alloy::primitives::{Address, B256};
use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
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

/// Publish a block snapshot and its JSON summary after checking the binary round trip.
pub(crate) fn save(snapshot: &Snapshot, summary: &[u8], dir: &Path) -> Result<PathBuf> {
    fs::create_dir_all(dir)?;
    let base = format!("snapshot_{}", snapshot.block);
    let path = dir.join(format!("{base}.bin"));
    let summary_path = dir.join(format!("{base}.json"));
    let staging = dir.join(format!(".{base}.{}", std::process::id()));
    fs::create_dir(&staging).context("cannot stage snapshot")?;
    let result = (|| -> Result<()> {
        let bytes = postcard::to_allocvec(snapshot)?;
        // Decode before publishing so format incompatibilities are caught at capture time.
        let _: Snapshot = postcard::from_bytes(&bytes)?;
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
    use serde_json::Value;
    use std::collections::BTreeSet;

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
