use alloy::primitives::Address;
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
pub(crate) struct Config {
    pub multicall: Address,
    pub weth: Address,
    pub exchanges: Vec<Exchange>,
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Exchange {
    pub name: String,
    pub factory: Address,
    pub router: Address,
}

impl Exchange {
    /// Stable identifiers used by the version 1 solver catalogs and their fee model.
    pub(crate) fn dex(&self) -> anyhow::Result<&'static str> {
        match self.name.as_str() {
            "Uniswap V2" => Ok("uniswap_v2"),
            "SushiSwap V2" => Ok("sushiswap"),
            name => anyhow::bail!("no supported fee model for exchange {name}"),
        }
    }
}
