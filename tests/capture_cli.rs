use std::process::Command;

#[test]
fn capture_export_and_scan_at_a_pinned_block() {
    let result = Command::new("python3")
        .arg("tests/fixtures/capture_cli.py")
        .arg(env!("CARGO_BIN_EXE_raven-snapshot"))
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .output()
        .expect("run the Python 3 integration fixture");
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
}
