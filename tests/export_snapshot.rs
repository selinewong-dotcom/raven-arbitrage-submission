use anyhow::{Context, Result};
use serde_json::Value;
use std::{fs, path::Path, process::Command};

#[test]
fn export_command_reproduces_both_recorded_solver_catalogs_offline() -> Result<()> {
    let data = Path::new(env!("CARGO_MANIFEST_DIR")).join("data");
    for block in [26_553_531, 26_553_595] {
        let result = Command::new(env!("CARGO_BIN_EXE_raven-snapshot"))
            .current_dir(&data)
            .env_remove("RPC_URL")
            .args(["export", &format!("snapshot_{block}.bin")])
            .output()?;
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let actual: Value = serde_json::from_slice(&result.stdout).context("read exported JSON")?;
        let expected: Value = serde_json::from_slice(&fs::read(
            data.join(format!("replay/catalog_{block}.json")),
        )?)?;
        assert_eq!(actual, expected);
    }
    Ok(())
}
