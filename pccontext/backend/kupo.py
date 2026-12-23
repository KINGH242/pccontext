from typing import Dict, List, Optional, Tuple, Union

import requests
from cachetools import Cache, LRUCache, TTLCache
from pycardano.address import Address
from pycardano.backend.base import GenesisParameters
from pycardano.backend.base import ProtocolParameters as PyCardanoProtocolParameters
from pycardano.backend.blockfrost import _try_fix_script
from pycardano.certificate import DRep
from pycardano.governance import (
    CommitteeColdCredential,
    CommitteeHotCredential,
    GovActionId,
)
from pycardano.hash import DatumHash, ScriptHash
from pycardano.nativescript import NativeScript
from pycardano.network import Network
from pycardano.plutus import (
    ExecutionUnits,
    PlutusV1Script,
    PlutusV2Script,
    PlutusV3Script,
)
from pycardano.pool_params import PoolOperator
from pycardano.serialization import RawCBOR
from pycardano.transaction import (
    Asset,
    AssetName,
    MultiAsset,
    TransactionInput,
    TransactionOutput,
    UTxO,
    Value,
)

from pccontext.backend import ChainContext
from pccontext.enums import Era
from pccontext.models import (
    ChainTip,
    CommitteeMemberInfo,
    CommitteeStateInfo,
    DRepInfo,
    DRepStakeEntry,
    GovActionInfo,
    GovActionVotes,
    KESPeriodInfo,
    SPOStakeEntry,
    StakeAddressInfo,
    StakePoolInfo,
)

__all__ = ["KupoChainContextExtension"]


def extract_asset_info(asset_hash: str) -> Tuple[str, ScriptHash, AssetName]:
    split_result = asset_hash.split(".")

    if len(split_result) == 1:
        policy_hex, asset_name_hex = split_result[0], ""
    elif len(split_result) == 2:
        policy_hex, asset_name_hex = split_result
    else:
        raise ValueError(f"Unable to parse asset hash: {asset_hash}")

    policy = ScriptHash.from_primitive(policy_hex)
    asset_name = AssetName.from_primitive(asset_name_hex)

    return policy_hex, policy, asset_name


class KupoChainContextExtension(ChainContext):
    _wrapped_backend: ChainContext
    _kupo_url: Optional[str]
    _utxo_cache: Cache
    _datum_cache: Cache
    _refetch_chain_tip_interval: int

    def __init__(
        self,
        wrapped_backend: ChainContext,
        kupo_url: Optional[str] = None,
        refetch_chain_tip_interval: int = 10,
        utxo_cache_size: int = 1000,
        datum_cache_size: int = 1000,
    ):
        self._kupo_url = kupo_url
        self._wrapped_backend = wrapped_backend
        self._refetch_chain_tip_interval = refetch_chain_tip_interval
        self._utxo_cache = TTLCache(ttl=self._refetch_chain_tip_interval, maxsize=utxo_cache_size)
        self._datum_cache = LRUCache(maxsize=datum_cache_size)

    @property
    def name(self) -> str:
        return "Kupo"

    @property
    def genesis_param(self) -> GenesisParameters:
        """Get chain genesis parameters"""
        return self._wrapped_backend.genesis_param

    @property
    def protocol_param(self) -> PyCardanoProtocolParameters:
        """Get chain protocol parameters"""
        return self._wrapped_backend.protocol_param

    @property
    def network(self) -> Network:
        """Get current network"""
        return self._wrapped_backend.network

    @property
    def epoch(self) -> int:
        """Current epoch number"""
        return self._wrapped_backend.epoch

    @property
    def last_block_slot(self) -> int:
        """Last block slot"""
        return self._wrapped_backend.last_block_slot

    def _utxos(self, address: str) -> List[UTxO]:
        """Get all UTxOs associated with an address.

        Args:
            address (str): An address encoded with bech32.

        Returns:
            List[UTxO]: A list of UTxOs.
        """
        key = (self.last_block_slot, address)
        if key in self._utxo_cache:
            return self._utxo_cache[key]

        if self._kupo_url:
            utxos = self._utxos_kupo(address)
        else:
            utxos = self._wrapped_backend.utxos(address)

        self._utxo_cache[key] = utxos

        return utxos

    def _get_datum_from_kupo(self, datum_hash: str) -> Optional[RawCBOR]:
        """Get datum from Kupo.

        Args:
            datum_hash (str): A datum hash.

        Returns:
            Optional[RawCBOR]: A datum.
        """
        datum = self._datum_cache.get(datum_hash, None)

        if datum is not None:
            return datum

        if self._kupo_url is None:
            raise AssertionError("kupo_url object attribute has not been assigned properly.")

        kupo_datum_url = self._kupo_url + "/datums/" + datum_hash
        datum_result = requests.get(kupo_datum_url).json()
        if datum_result and datum_result["datum"] != datum_hash:
            datum = RawCBOR(bytes.fromhex(datum_result["datum"]))

        self._datum_cache[datum_hash] = datum
        return datum

    def _utxos_kupo(self, address: str) -> List[UTxO]:
        """Get all UTxOs associated with an address with Kupo.
        Since UTxO querying will be deprecated from Ogmios in next
        major release: https://ogmios.dev/mini-protocols/local-state-query/.

        Args:
            address (str): An address encoded with bech32.

        Returns:
            List[UTxO]: A list of UTxOs.
        """
        if self._kupo_url is None:
            raise AssertionError("kupo_url object attribute has not been assigned properly.")

        kupo_utxo_url = self._kupo_url + "/matches/" + address + "?unspent"
        results = requests.get(kupo_utxo_url).json()

        utxos = []

        for result in results:
            tx_id = result["transaction_id"]
            index = result["output_index"]

            if result["spent_at"] is None:
                tx_in = TransactionInput.from_primitive([tx_id, index])

                lovelace_amount = result["value"]["coins"]

                script = None
                script_hash = result.get("script_hash", None)
                if script_hash:
                    kupo_script_url = self._kupo_url + "/scripts/" + script_hash
                    script = requests.get(kupo_script_url).json()
                    if script["language"] == "plutus:v3":
                        script = PlutusV3Script(bytes.fromhex(script["script"]))
                        script = _try_fix_script(script_hash, script)
                    elif script["language"] == "plutus:v2":
                        script = PlutusV2Script(bytes.fromhex(script["script"]))
                        script = _try_fix_script(script_hash, script)
                    elif script["language"] == "plutus:v1":
                        script = PlutusV1Script(bytes.fromhex(script["script"]))
                        script = _try_fix_script(script_hash, script)
                    elif script["language"] == "native":
                        script = NativeScript.from_cbor(script["script"])
                    else:
                        raise ValueError(f"Unknown script language {script['language']}")

                datum = None
                datum_hash = DatumHash.from_primitive(result["datum_hash"]) if result["datum_hash"] else None
                # Kupo gives the hash of inline datums too, and can know the datum behind a
                # hash. An output carries one or the other, never both.
                if datum_hash and result.get("datum_type", "inline") == "inline":
                    datum = self._get_datum_from_kupo(result["datum_hash"])
                    if datum is None:
                        raise ValueError(f"Kupo has no datum for the inline datum of {tx_id}#{index}")
                    datum_hash = None

                if not result["value"]["assets"]:
                    tx_out = TransactionOutput(
                        Address.from_primitive(address),
                        amount=lovelace_amount,
                        datum_hash=datum_hash,
                        datum=datum,
                        script=script,
                    )
                else:
                    multi_assets = MultiAsset()

                    for asset, quantity in result["value"]["assets"].items():
                        policy_hex, policy, asset_name_hex = extract_asset_info(asset)
                        multi_assets.setdefault(policy, Asset())[asset_name_hex] = quantity

                    tx_out = TransactionOutput(
                        Address.from_primitive(address),
                        amount=Value(lovelace_amount, multi_assets),
                        datum_hash=datum_hash,
                        datum=datum,
                        script=script,
                    )
                utxos.append(UTxO(tx_in, tx_out))
            else:
                continue

        return utxos

    def submit_tx_cbor(self, cbor: Union[bytes, str]):
        """Submit a transaction to the blockchain.

        Args:
            cbor (Union[bytes, str]): The transaction to be submitted.

        Raises:
            :class:`InvalidArgumentException`: When the transaction is invalid.
            :class:`TransactionFailedException`: When fails to submit the transaction to blockchain.
        """
        return self._wrapped_backend.submit_tx_cbor(cbor)

    def evaluate_tx_cbor(self, cbor: Union[bytes, str]) -> Dict[str, ExecutionUnits]:
        """Evaluate execution units of a transaction.

        Args:
            cbor (Union[bytes, str]): The serialized transaction to be evaluated.

        Returns:
            Dict[str, ExecutionUnits]: A list of execution units calculated for each of the transaction's redeemers

        Raises:
            :class:`TransactionFailedException`: When fails to evaluate the transaction.
        """
        return self._wrapped_backend.evaluate_tx_cbor(cbor)

    def stake_address_info(self, stake_address: str) -> List[StakeAddressInfo]:
        """Get the stake address information.

        Args:
            stake_address (str): The stake address.

        Returns:
            List[StakeAddressInfo]: The stake address information.
        """
        return self._wrapped_backend.stake_address_info(stake_address)

    # Kupo indexes UTxOs and datums only. Everything below is chain, pool and
    # governance state it never sees, so it delegates to the wrapped backend
    # and inherits that backend's support — including its NotImplementedError.

    @property
    def era(self) -> Optional[Era]:
        """Get the current era"""
        return self._wrapped_backend.era

    @property
    def chain_tip(self) -> ChainTip:
        """Get the current chain tip"""
        return self._wrapped_backend.chain_tip

    def utxo(self, tx_input: TransactionInput) -> Optional[Tuple[UTxO, bool]]:
        """Resolve a single UTxO by transaction input"""
        return self._wrapped_backend.utxo(tx_input)

    def stake_pools(self) -> List[PoolOperator]:
        """Get all registered stake pools"""
        return self._wrapped_backend.stake_pools()

    def stake_pool_info(self, pool_id: str, strict: bool = False) -> StakePoolInfo:
        """Get a stake pool's information"""
        return self._wrapped_backend.stake_pool_info(pool_id, strict)

    def kes_period_info(
        self,
        pool: Optional[PoolOperator] = None,
        op_cert: Optional[Union[bytes, str]] = None,
    ) -> KESPeriodInfo:
        """Get KES period information for an operational certificate"""
        return self._wrapped_backend.kes_period_info(pool, op_cert)

    def treasury(self) -> int:
        """Get the treasury balance"""
        return self._wrapped_backend.treasury()

    def drep_info(self, drep: DRep) -> DRepInfo:
        """Get a DRep's information"""
        return self._wrapped_backend.drep_info(drep)

    def gov_action_info(self, gov_action_id: GovActionId) -> GovActionInfo:
        """Get a governance action's information"""
        return self._wrapped_backend.gov_action_info(gov_action_id)

    def gov_action_votes(self, gov_action_id: GovActionId) -> GovActionVotes:
        """Get the votes recorded against a governance action"""
        return self._wrapped_backend.gov_action_votes(gov_action_id)

    def gov_actions_all(self) -> List[GovActionVotes]:
        """Get all active governance proposals with their votes"""
        return self._wrapped_backend.gov_actions_all()

    def committee_member_info(
        self,
        cold: Optional[CommitteeColdCredential] = None,
        hot: Optional[CommitteeHotCredential] = None,
    ) -> CommitteeMemberInfo:
        """Get a committee member's information"""
        return self._wrapped_backend.committee_member_info(cold, hot)

    def committee_state(self) -> CommitteeStateInfo:
        """Get the constitutional committee state"""
        return self._wrapped_backend.committee_state()

    def drep_stake_distribution(self) -> List[DRepStakeEntry]:
        """Get the DRep stake distribution"""
        return self._wrapped_backend.drep_stake_distribution()

    def spo_stake_distribution(self) -> List[SPOStakeEntry]:
        """Get the stake pool stake distribution"""
        return self._wrapped_backend.spo_stake_distribution()
