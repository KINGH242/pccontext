## v0.10.0 (2026-12-30)

### Behaviour changes

- Transactions from the staking, delegation and withdrawal builders now expire 1 hour after the latest block. They had no expiry before. If signing can take longer than that, pass a longer `ttl`, for example `ttl=timedelta(days=1)`, or `ttl=None` for no expiry.

### Feat

- set a ttl on generated transactions, 1 hour by default

## v0.9.3 (2026-12-29)

### Security

- If you called `submit_tx()` with 0.9.2 or earlier, check your logs for API keys. A failed submission through Blockfrost, Demeter, Koios, Nexus or Iagon Insight logged the key at the default level, and a successful one logged it at debug level. Replace any key that others could have read there.

### Behaviour changes

- `submit_tx()` and `submit_tx_cbor()` on Koios raise `TransactionFailedException` when the transaction is refused, instead of returning the refusal. After a timeout the transaction may still have been accepted, so look up its hash before trying again.

### Fix

- raise when Koios refuses a transaction
- keep API keys out of the log when submitting a transaction

## v0.9.2 (2026-12-23)

### Behaviour changes

- Koios reference scripts now have their on-chain hash. If you re-wrapped them to work around the old result, stop doing so.
- A failed Koios address query raises instead of returning an empty list.
- `stake_pools()` on Koios leaves out retired pools.
- Kupo raises when it reports an inline datum it cannot supply, instead of returning its hash.
- A decentralization parameter reported as 0 reads as 0, not `None`.

### Fix

- wait exactly as long as asked when reading reference scripts
- raise when Kupo cannot supply an inline datum
- keep Koios UTxO pages consistent when the address changes
- keep protocol parameters that are 0
- read every page of Koios UTxOs and stake pools
- read native reference scripts through Nexus
- read native reference scripts and hashed datums through Kupo
- read native reference scripts and exact inline datums through cardano-cli
- name vote and proposal units as PyCardano expects in Blockfrost, Demeter and Yaci
- keep inline datum bytes in Nexus address UTxOs
- raise TransactionFailedException when Blockfrost or Demeter refuse an evaluation
- refresh Blockfrost and Demeter protocol parameters after an epoch boundary
- return reference scripts from Iagon Insight UTxO lookups
- send the transaction when evaluating through Koios
- refresh Koios epoch data after an epoch boundary
- parse native tokens in Koios UTxOs
- read Koios inline datums and keep reference script hashes

### Perf

- read reference scripts in parallel and once through Blockfrost, Demeter and Iagon

## v0.9.1 (2026-12-09)

### Build

- **deps**: bump setuptools to 84.1.0, filelock to 4.4.1 and virtualenv to 21.17.1 to clear Dependabot alerts

## v0.9.0 (2026-12-08)

### Feat

- Iagon Insight on preview, and an empty list for unknown stake addresses
- Demeter, Iagon Insight and Nexus chain contexts and keyless Blockfrost-compatible endpoints
- rebuild the Ogmios context on pyogmios for Ogmios v7

### Fix

- install the project when Read the Docs builds the docs
- spell out Generator's type arguments for Python 3.11 and 3.12
- reject addresses without a stake credential in explorer and Koios lookups
- unwrap Yaci native script JSON and reject script-hash pool owners
- round coins per UTxO byte down and keep exact ratios in the models
- keep bootstrap witnesses and indefinite-list plutus data when assembling
- **deps**: require yaci-client 1.0.1

### Refactor

- tighten types the type checker flagged

## 0.8.2 (2026-09-21)

### Fix

- make the Yaci DevKit context work against a live devnet
- expand the reference-script fee for pycardano and keep nested model values

## 0.8.1 (2026-09-13)

### Fix

- detect how cardano-cli wrapped a reference script

## 0.8.0 (2026-09-06)

### Feat

- close the remaining gaps on Ogmios, Yaci and the offline context
- implement Blockfrost committee queries against the fork
- derive the current era on the Blockfrost backend
- implement Koios governance queries against the fork
- use blockfrost-python 0.7.0 governance endpoints
- implement the extended queries across four backends
- extend ChainContext with stake, pool and governance queries

### Fix

- degrade gracefully when a client lacks a governance endpoint
- distinguish unknown stake from measured zero
- serialise every enum in BaseModel.to_dict

## 0.7.4 (2026-09-06)

### Fix

- install docs dependencies into the Read the Docs build environment

## 0.7.3 (2026-09-06)

### Fix

- point homepage at this project
- correct author email typo in package metadata

## 0.7.2 (2026-09-06)

### Fix

- restore Python 3.10/3.11 compatibility

## 0.7.1 (2026-09-06)

### Fix

- resolve Dependabot security advisories in dependencies

## 0.7.0 (2026-09-06)

### Feat

- evaluate plutus script costs in CardanoCliChainContext

### Fix

- key cost models by position for pycardano

## 0.6.0 (2026-01-29)

### Feat

- support hex and bech32 formats for pool_id and drep_id in stake delegation functions
- add blockchain explorer implementations and example usage

### Fix

- add exception handling for unsupported networks
- handle hex or bech32 in get_drep function

## 0.5.6 (2026-01-20)

### Fix

- update pycardano to version 0.19.0

## 0.5.5 (2025-12-09)

### Fix

- update to latest pycardano
- sort imports in assemble.py

## 0.5.4 (2025-08-14)

### Fix

- allow multiple types for plutus_data in transaction witness set

## 0.5.3 (2025-08-09)

### Fix

- update plutus data in transaction witness set instead of extending

## 0.5.2 (2025-07-30)

### Fix

- pass initial transaction witness set to be updated rather than overwritten

## 0.5.1 (2025-07-21)

### Fix

- update transaction handling in assemble, sign, and witness functions to use entire transaction

### Refactor

- streamline transaction handling in stake address functions

## 0.5.0 (2025-06-17)

### Feat

- enhance transaction signing with optional signing keys for multiple transaction types
- add witness function for transaction signing with multiple keys
- add methods for network conversion and CLI arguments in Network enum

### Fix

- add transaction-related functions to the module for improved usability
- enhance BlockFrostChainContext with improved network handling and error management

### Refactor

- reorganize import statements for improved readability and consistency
- update network references to use unified Network enum in tests
- simplify CardanoCliNetwork usage and improve network argument handling

## 0.4.1 (2025-05-14)

### Fix

- handle zero rewards case and streamline withdrawal input handling
- cast withdrawable amount to int for reward account balance

## 0.4.0 (2025-05-13)

### Feat

- add functions for stake address registration and delegation, vote delegation, and combined operations

### Refactor

- simplify stake and vote delegation logic by using helper functions

## 0.3.4 (2025-05-09)

### Fix

- enhance stake address validation with active and active_epoch checks

## 0.3.3 (2025-05-09)

### Fix

- add active attribute to StakeAddressInfo and update registration check

## 0.3.2 (2025-05-08)

### Fix

- fix access to rewards_state attributes in StakeAddressInfo

## 0.3.1 (2025-05-05)

### Fix

- handle DRep ID processing for VERIFICATION_KEY_HASH with CIP129

## 0.3.0 (2025-05-04)

### Feat

- add transaction assembly and signing functionality

### Fix

- store transaction ID from command execution

## 0.2.12 (2025-04-21)

### Fix

- remove network args from tx id
- handle protocol parameters better

## 0.2.11 (2025-04-03)

### Fix

- add property_from_dict to handle genesis

## 0.2.10 (2025-04-03)

### Fix

- set default era to Conway

## 0.2.9 (2025-04-03)

### Fix

- create genesis params from config files

## 0.2.8 (2025-03-21)

### Fix

- update to latest pycardano

## 0.2.7 (2025-02-04)

### Fix

- add compatibility with Python 3.13

## 0.2.6 (2025-01-10)

### Fix

- convert time to int timestamp

## 0.2.5 (2025-01-10)

### Fix

- save genesis_param

## 0.2.4 (2024-11-26)

### Fix

- use correct Shelley

## 0.2.3 (2024-11-26)

### Fix

- handle transactions with latest cli

## 0.2.2 (2024-11-07)

### Fix

- return instead of raise
- add sort keys
- use PyCardano base models

## 0.2.1 (2024-11-02)

### Fix

- add calculate epoch and tip to OffflineContext

## 0.2.0 (2024-10-24)

### Feat

- added yaci devkit as a backend

### Fix

- improve reference script handling
- add PlutusV3 support
- improve handle various property names
- use Network and Era enum
- add network enum for network name
- add plutusV3 support and protocol_param from wrapped_backend
- add plutusV3 support
- update backends to output PycardanoProtocolParameters
- update models with latest changes
