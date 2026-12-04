use alloy::{
    primitives::{Address, B256, Bytes, U64},
    rpc::client::RpcClient,
    sol,
    sol_types::SolCall,
};
use anyhow::{Context, Result, anyhow, ensure};
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::{Duration, Instant};

sol! {
    struct Call3 { address target; bool allowFailure; bytes callData; }
    struct Reply { bool success; bytes returnData; }
    function aggregate3(Call3[] calls) returns (Reply[]);
    function allPairsLength() returns (uint256);
    function allPairs(uint256 index) returns (address);
    function getPair(address tokenA, address tokenB) returns (address);
    function token0() returns (address);
    function token1() returns (address);
    function getReserves() returns (uint112 r0, uint112 r1, uint32 timestamp);
    function decimals() returns (uint8);
}

/// Encode one read for Multicall3 and allow per-contract failures.
pub(crate) fn read<C: SolCall>(target: Address, call: C) -> Call3 {
    Call3 {
        target,
        allowFailure: true,
        callData: call.abi_encode().into(),
    }
}

#[derive(Deserialize)]
struct Header {
    number: U64,
    hash: B256,
}

pub(crate) struct Rpc {
    client: RpcClient,
    pub requests: usize,
    pub elapsed: Duration,
    multicall: Address,
}

impl Rpc {
    /// Create a read-only RPC client for the configured Multicall3 contract.
    pub fn new(url: &str, multicall: Address) -> Result<Self> {
        let url = url.parse().context("invalid RPC_URL")?;
        Ok(Self {
            client: RpcClient::new_http(url),
            requests: 0,
            elapsed: Duration::ZERO,
            multicall,
        })
    }

    async fn request(&mut self, method: &'static str, params: Value) -> Result<Value> {
        let start = Instant::now();
        self.requests += 1;
        let reply = self.client.request(method, params).await;
        self.elapsed += start.elapsed();
        // HTTP errors may contain a private provider URL.
        reply.map_err(|err| {
            if let Some(payload) = err.as_error_resp() {
                anyhow!("{method} returned RPC error {}", payload.code)
            } else {
                anyhow!("{method} transport or response error")
            }
        })
    }

    /// Require Ethereum mainnet before interpreting factory addresses.
    pub async fn check_chain(&mut self) -> Result<()> {
        ensure!(
            self.request("eth_chainId", json!([])).await? == "0x1",
            "expected Ethereum mainnet"
        );
        Ok(())
    }

    /// Resolve the requested number or finalized tag to a block hash.
    pub async fn header(&mut self, block: Option<u64>) -> Result<(u64, B256)> {
        let tag = block.map_or_else(|| "finalized".to_owned(), |n| format!("{n:#x}"));
        let header: Header = serde_json::from_value(
            self.request("eth_getBlockByNumber", json!([tag, false]))
                .await?,
        )
        .with_context(|| format!("missing block header for {tag}"))?;
        let number = header.number.to::<u64>();
        ensure!(
            block.is_none_or(|n| n == number),
            "wrong block returned for {tag}"
        );
        Ok((number, header.hash))
    }

    /// Read at most 100 contracts per RPC request, preserving input order.
    pub async fn batch(&mut self, calls: Vec<Call3>, block: B256) -> Result<Vec<Option<Bytes>>> {
        let mut results = Vec::with_capacity(calls.len());
        for chunk in calls.chunks(100) {
            let data = Bytes::from(
                aggregate3Call {
                    calls: chunk.to_vec(),
                }
                .abi_encode(),
            );
            let params = json!([{"to":self.multicall,"data":data},{"blockHash":block,"requireCanonical":true}]);
            let raw: Bytes = serde_json::from_value(self.request("eth_call", params).await?)?;
            let replies = aggregate3Call::abi_decode_returns_validate(&raw)
                .context("invalid aggregate3 response")?;
            ensure!(replies.len() == chunk.len(), "incomplete Multicall batch");
            results.extend(
                replies
                    .into_iter()
                    .map(|r| r.success.then_some(r.returnData)),
            );
        }
        Ok(results)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn recorded_pair_matches_independent_reads() -> Result<()> {
        let fixture: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/multicall_response.json"))?;
        let raw: Bytes = serde_json::from_value(fixture["result"].clone())?;
        let replies = aggregate3Call::abi_decode_returns_validate(&raw)?;
        let direct: Vec<Bytes> = serde_json::from_value(fixture["direct"].clone())?;
        assert_eq!(replies.len(), 3);
        assert_eq!(direct.len(), 3);
        for (reply, expected) in replies.iter().zip(&direct) {
            assert!(reply.success);
            assert_eq!(reply.returnData, *expected);
        }
        assert_eq!(
            token0Call::abi_decode_returns_validate(&direct[0])?,
            "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48".parse::<Address>()?
        );
        assert_eq!(
            token1Call::abi_decode_returns_validate(&direct[1])?,
            "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2".parse::<Address>()?
        );
        let reserves = getReservesCall::abi_decode_returns_validate(&direct[2])?;
        assert!(!reserves.r0.is_zero() && !reserves.r1.is_zero());
        Ok(())
    }
}
