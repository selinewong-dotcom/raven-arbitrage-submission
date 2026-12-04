"""Build the release compare_capture example, then run with RPC_URL set."""
import argparse
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from time import perf_counter

from raven.__main__ import scan
from raven.capture import CaptureError, _call, _rpc, _words, capture
from raven.snapshot import write_json

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "target/release/examples/compare_capture"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"


def rust(mode):
    return json.loads(subprocess.check_output([ADAPTER, mode], cwd=ROOT))


def python_refresh(url, pin, pools):
    def read_batch(rows):
        calls = [_call(row["pool_id"], "0x0902f1ac", pin) for row in rows]
        return [tuple(_words(reply, 3)[:2]) for reply in _rpc(url, calls)]

    start = perf_counter()
    batches = [pools[i:i+10] for i in range(0, len(pools), 10)]
    with ThreadPoolExecutor(max_workers=4) as workers:
        observed = [pair for batch in workers.map(read_batch, batches) for pair in batch]
    seconds = perf_counter() - start
    assert observed == [(int(p["reserve0"]), int(p["reserve1"])) for p in pools]
    return {"seconds": seconds, "requests": len(batches), "matched_pools": len(pools)}


def compare(native_discovery):
    url = os.environ["RPC_URL"]
    catalog = rust("catalog")
    pools = catalog["pools"]
    pin = {"blockHash": catalog["block_hash"], "requireCanonical": True}
    report = {"block": catalog["block_number"], "block_hash": catalog["block_hash"],
              "pool_count": len(pools), "scope": "known-pool getReserves on the same RPC endpoint; discovery, file I/O and comparison excluded",
              "python": [], "rust": []}
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "catalog.json"
        write_json(path, catalog)
        result = scan(path, WETH, 10**18, 3, False, 1)
        assert result == scan(path, WETH, 10**18, 3, True, 1)
        report["python_scan_on_rust_data"] = result
        print("Python solver",result["verified_profitable_route_count"],"routes",flush=True)
        started = perf_counter()
        old = capture(url, len(pools), catalog["block_number"], catalogs=[path])
        report["python_catalog_capture_seconds"] = perf_counter() - started
        assert old["block_hash"] == catalog["block_hash"]
        assert old["pools"] == pools
        report["old_capture_exact_pool_matches"] = len(pools)

    runs = {"python": lambda: python_refresh(url, pin, pools), "rust": lambda: rust("refresh")}
    for iteration in range(7):
        order = ["rust","python"] if iteration % 2 == 0 else ["python","rust"]
        for name in order:
            sample = runs[name]()
            if iteration:  # one warm-up per method
                report[name].append(sample)
            print(name, round(sample["seconds"],3),flush=True)
    report["median_seconds"] = {name: median(r["seconds"] for r in report[name]) for name in runs}
    if native_discovery:
        started = perf_counter()
        try:
            old_default = capture(url, len(pools), catalog["block_number"])
        except CaptureError as exc:
            report["python_default_capture"] = {"error": str(exc), "seconds": perf_counter()-started}
        else:
            report["python_default_capture"] = {
                "seconds": perf_counter()-started, "pools": len(old_default["pools"]),
                "overlap": len({p["pool_id"] for p in pools} & {p["pool_id"] for p in old_default["pools"]}),
                "coverage": old_default["discovery"]}
    return report


def main():
    parser = argparse.ArgumentParser(description="Compare both readers on a shared Ethereum block.")
    parser.add_argument("--fresh", action="store_true", help="capture a recent finalized block first")
    parser.add_argument("--native-discovery", action="store_true", help="also exercise Python's GeckoTerminal discovery")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        if args.fresh:
            subprocess.run([ROOT / "target/release/raven-snapshot", "snapshot", "--pools", "300", "--output", work],
                           cwd=ROOT, check=True)
            source, = Path(work).glob("*.bin")
            os.environ["RAVEN_SNAPSHOT"] = str(source)
        report = compare(args.native_discovery)
        if args.fresh:
            report["rust_full_capture"] = json.loads(source.with_suffix(".json").read_text())
        write_json(ROOT / "results/capture-comparison.json", report)


if __name__ == "__main__":
    main()
