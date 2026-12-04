"""Exercise the Rust capture and Python scanner against exact JSON-RPC request/response pairs."""
import json
import os
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread


def address(n):
    return f"0x{n:040x}"


def word(n):
    return f"{n:064x}"


def tuple_array(entries):
    """ABI encoding of a single dynamic array of dynamic tuples, each supplied as hex."""
    offset = 32 * len(entries)
    offsets = []
    for entry in entries:
        offsets.append(word(offset))
        offset += len(entry) // 2
    return word(32) + word(len(entries)) + "".join(offsets + entries)


BLOCK = "0x" + "aa" * 32
MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
UNISWAP = "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f"
SUSHISWAP = "0xc0aee478e3658e2610c5f7a4a2e1777ce9e4f2ac"


def multicall(*reads):
    calls, answers = [], []
    for target, calldata, result in reads:
        size = len(calldata) // 2
        calls.append(word(int(target, 16)) + word(1) + word(96) + word(size)
                     + calldata.ljust(64 * ((size + 31) // 32), "0"))
        answers.append(word(1) + word(64) + word(len(result) // 2) + result)
    params = [{"to": MULTICALL, "data": "0x82ad56cb" + tuple_array(calls)},
              {"blockHash": BLOCK, "requireCanonical": True}]
    return "eth_call", params, "0x" + tuple_array(answers)


def exchange_pair(factory, pair):
    return factory, "e6a43905" + word(1) + word(2), word(pair)


class FixtureRPC(BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        actual = (req["method"], req["params"])
        expected = self.server.queue.popleft() if self.server.queue else None
        if expected and actual == expected[:2]:
            reply = {"result": expected[2]}
        else:
            self.server.errors.append(f"Unexpected request: {actual}; expected {expected}")
            reply = {"error": {"code": -32602, "message": "fixture request mismatch"}}
        body = json.dumps(dict(reply, id=req["id"], jsonrpc="2.0")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def check_capture(binary, server, source, output, reads, expected_ids=(), *, focus=None, reorg=False, stale=False):
    header = {"number": "0x2a", "hash": BLOCK}
    final = dict(header, hash="0x" + "bb" * 32) if reorg else header
    server.queue = deque([("eth_chainId", [], "0x1"), ("eth_getBlockByNumber", ["finalized", False], header),
                          *reads])
    if not stale:
        server.queue.append(("eth_getBlockByNumber", ["0x2a", False], final))
    server.errors = []
    url = f"http://127.0.0.1:{server.server_port}"
    env = dict(os.environ, RPC_URL=url, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    args = [binary, "snapshot", "--output", str(output), "--pools", "2"]
    if source:
        args.extend(["--catalog", str(source)])
    if focus:
        args.extend(["--start", focus, "--max-hops", "2"])
    run = subprocess.run(args, env=env, capture_output=True, text=True, timeout=20)
    assert not server.errors, server.errors
    assert not server.queue, (run.stderr, list(server.queue))
    path = output / "snapshot_42.bin"
    if reorg or stale:
        reason = "no verified nonempty pools" if stale else "block hash changed"
        assert run.returncode and reason in run.stderr, run.stderr
        assert not path.exists() and not path.with_suffix(".json").exists()
        return
    assert run.returncode == 0, run.stderr
    exported = subprocess.check_output([binary, "export", str(path)])
    catalog = json.loads(exported)
    assert catalog["block_hash"] == BLOCK and catalog["block_number"] == 42
    assert [row["pool_id"] for row in catalog["pools"]] == [address(n) for n in expected_ids]
    solver_input = output / "solver.json"
    solver_input.write_bytes(exported)
    answer = json.loads(subprocess.check_output([sys.executable, "-m", "raven", "scan", str(solver_input),
                        "--start", focus or address(1), "--max-input", "100", "--max-hops", "2", "--json"]))
    assert answer["verified_profitable_route_count"] == (1 if expected_ids else 0)


def main(binary):
    # The first row has a stale address. The last one sits beyond the two-pool limit.
    pairs = [(99, "uniswap_v2"), (21, "uniswap_v2"), (20, "sushiswap"), (19, "sushiswap")]
    rows = [dict(pool_id=address(i), token0=address(1), token1=address(2), dex=dex,
                 fee_bps=30, reserve0="1", reserve1="1") for i, dex in pairs]
    lookup = exchange_pair(UNISWAP, 21)
    uni_reserves = (address(21), "0902f1ac", word(1000) + word(2000) + word(0))
    sushi_reserves = (address(20), "0902f1ac", word(1000) * 2 + word(0))
    decimals = multicall((address(1), "313ce567", word(18)), (address(2), "313ce567", word(18)))
    reads = [multicall(lookup, lookup), multicall(uni_reserves), multicall(exchange_pair(SUSHISWAP, 20)),
             multicall(sushi_reserves), decimals]
    # Pool 22 has no round trip to token 1. Discovery must read its tokens and skip its reserves.
    discovery = [multicall((UNISWAP, "574f2ba3", word(2)), (SUSHISWAP, "574f2ba3", word(1))),
                 multicall((UNISWAP, "1e3dd18b" + word(0), word(21)), (UNISWAP, "1e3dd18b" + word(1), word(22))),
                 multicall((address(21), "0dfe1681", word(1)), (address(21), "d21220a7", word(2)),
                           (address(22), "0dfe1681", word(3)), (address(22), "d21220a7", word(4))),
                 multicall((SUSHISWAP, "1e3dd18b" + word(0), word(20))),
                 multicall((address(20), "0dfe1681", word(1)), (address(20), "d21220a7", word(2))),
                 multicall(uni_reserves, sushi_reserves), decimals]
    with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), FixtureRPC) as server:
        root = Path(tmp)
        source = root / "previous.json"
        catalog = dict(schema_version=1, chain_id=1, block_number=41,
                       block_hash="0x" + "cc" * 32, source="fixture", pools=rows)
        source.write_text(json.dumps(catalog))
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            check_capture(binary, server, source, root / "full", reads, (21, 20))
            check_capture(binary, server, None, root / "factory", discovery, (20, 21), focus=address(1))
            check_capture(binary, server, source, root / "empty", [], focus=address(3))
            check_capture(binary, server, source, root / "reorg", [], focus=address(3), reorg=True)
            source.write_text(json.dumps(dict(catalog, pools=rows[:1])))
            check_capture(binary, server, source, root / "stale", [multicall(lookup)], stale=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main(sys.argv[1])
