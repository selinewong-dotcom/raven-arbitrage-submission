# execution check: blocked by historical state access

## status

requested state: ethereum block **26,573,667**, hash `0x09459499270e017b48a84cab915a46b1f6420703ca3aa1ef6c5a5a70370105b4`.

**neither route was executed.** local fork initialization could not complete against the available public endpoints. therefore swap success, actual token receipts and final weth receipts are unmeasured, not zero and not evidence of a token restriction. no mainnet transaction was submitted. no solver code was changed.

## token metadata and manual checks

historical calls for `name()`, `symbol()`, `decimals()` and `totalSupply()` were attempted for both tokens. the final saved batch rejected all eight calls with `Archive requests require a personal token`. no complete verified metadata table is available. ids 1–4 correspond to the first token and ids 5–8 to the second, in the method order above. [saved responses](metadata-rpc.json)

| token | historical metadata status | explorer |
| --- | --- | --- |
| `0x86fadb80d8d2cff3c3680819e4da99c10232ba0f` | blocked | [etherscan contract](https://etherscan.io/address/0x86fadb80d8d2cff3c3680819e4da99c10232ba0f#code) |
| `0x4d13d624a87baa278733c068a174412afa9ca6c8` | blocked | [etherscan contract](https://etherscan.io/address/0x4d13d624a87baa278733c068a174412afa9ca6c8#code) |

check transfer logic, fee exemptions, blacklist and pause conditions, trading enablement, and proxy implementation/admin changes. explorer state today need not equal state at the requested block. metadata alone cannot establish whether transfers or swaps are permitted.

## expected values, not execution results

| catalog | swaps | solver input, weth | solver predicted final weth | execution |
| --- | ---: | ---: | ---: | --- |
| 1,752 pools | 3 | 0.015294157429340038 | 0.614780875897791337 | not run |
| 300 pools, control | 4 | 0.002453770954581723 | 0.002467940370227725 | not run |

routes and pool sequences remain in the [larger scan](../1752/scan.json) and [control scan](../300/scan.json). no actual received amounts are claimed.

## attempted infrastructure

anvil was absent. official Foundry v1.10.1 binaries were downloaded into `/tmp/raven-foundry`, without changing the solver. version commit: `7c15a1dd0ca75f2b4d6d7961ac55aacbe5cf6378`.

- publicnode: anvil failed to create genesis because historical account reads required a personal archive token.
- dRPC: a simple historical balance probe succeeded, but anvil initialization failed with HTTP 429, public endpoint rate limit.
- 1rpc: historical metadata calls returned the same archive-token requirement; the unsuccessful fork startup was stopped.
- additional probes to llama and blockpi failed with 525 and 404 responses respectively.

## prepared continuation

[execution_check.py](../../../benchmarks/execution_check.py) is a measurement-only harness, not solver code. it reads `RPC_URL` for historical metadata and sends mutations only to `http://127.0.0.1:18545`, asserting local chain id 31337. start anvil with an archive-capable endpoint at the pinned block, then run the harness with the same endpoint. do not place private endpoint credentials in this report or commit them.

the harness impersonates weth-holding pool account `0xb4e16d0168e52d35cacd2c6185b44281ec28c9dc`, verifies its balance, and funds only its local native-eth gas balance. it does not alter token balances or reserves. this is a contract account, so any eventual result is specific to that impersonated sender, not proof of unrestricted trading by a fresh wallet.

for each leg it transfers the available input to the pair, requests the solver's predicted output using `swap`, and records both the pair's actual input increase and the recipient's actual output increase. it stops on a reverted transfer or swap and records the receipt and attempted trace. the fork is reverted to its initial snapshot before the control route. transfer and swap are separate local transactions, so a failed swap does not undo its preceding transfer; this is a diagnostic test, not an atomic production arbitrage transaction.

[execution.json](execution.json) and [rpc-transcript.json](rpc-transcript.json) record the failed harness attempt, not successful execution. an archive-capable RPC endpoint is required to complete the requested check.
