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
