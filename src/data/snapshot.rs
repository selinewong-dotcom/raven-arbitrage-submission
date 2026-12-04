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
