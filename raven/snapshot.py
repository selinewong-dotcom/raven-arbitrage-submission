"""Snapshot validation and atomic writes for repeatable offline scans."""

import json
import os
import re
import tempfile
from pathlib import Path

from .solver import Pool


def raw_integer(value, label):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError(f"{label} must be a nonnegative integer in raw units")


def read_snapshot(path):
    with Path(path).open(encoding="utf-8") as stream:
        return parse_snapshot(json.load(stream))


def parse_snapshot(snapshot):
    """Validate the portable JSON format from a saved file or the Rust exporter."""
    if not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1:
        raise ValueError("expected a version 1 pool snapshot")
    if not isinstance(snapshot.get("source"), str) or not snapshot["source"].strip():
        raise ValueError("snapshot needs a source")
    kind = snapshot.get("kind", "ethereum_mainnet")
    if kind not in ("synthetic", "ethereum_mainnet", "receipt_reconstruction"):
        raise ValueError("unknown snapshot kind")
    synthetic = kind == "synthetic"
    if not synthetic:
        if type(snapshot.get("chain_id")) is not int or snapshot["chain_id"] != 1:
            raise ValueError("only Ethereum mainnet and explicitly synthetic snapshots are supported")
        number = raw_integer(snapshot.get("block_number"), "block_number")
        block_hash = snapshot.get("block_hash")
        if kind == "receipt_reconstruction":
            evidence = snapshot.get("provenance")
            first_in_next_block = (isinstance(evidence, dict)
                                   and evidence.get("transaction_block_number") == number + 1
                                   and type(evidence.get("transaction_index")) is int
                                   and evidence["transaction_index"] == 0
                                   and re.fullmatch(r"0x[0-9a-fA-F]{64}", str(evidence.get("transaction_hash"))))
            if not first_in_next_block:
                raise ValueError("reconstruction needs the first transaction in the following block")
        if (block_hash is not None or kind != "receipt_reconstruction") and not re.fullmatch(r"0x[0-9a-fA-F]{64}", str(block_hash)):
            raise ValueError("snapshot needs a 32-byte block hash")
    if not isinstance(snapshot.get("pools"), list):
        raise ValueError("snapshot needs a list of pools")
    pools = []
    seen = set()
    for i, row in enumerate(snapshot["pools"]):
        if not isinstance(row, dict):
            raise ValueError(f"pool {i} must be an object")
        ids = []
        for field in ("pool_id", "token0", "token1"):
            value = row.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"pool {i} needs {field}")
            if not synthetic:
                if not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
                    raise ValueError(f"pool {i} has an invalid {field} address")
                value = value.lower()
            ids.append(value)
        if ids[0] in seen:
            raise ValueError(f"duplicate pool ID {ids[0]}")
        seen.add(ids[0])
        reserves = [raw_integer(row.get(key), key) for key in ("reserve0", "reserve1")]
        fee = raw_integer(row.get("fee_bps"), "fee_bps")
        pools.append(Pool(*ids, *reserves, fee))
    return snapshot, pools


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8")
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
