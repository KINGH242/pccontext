"""A chain context backed by Iagon Insight's own API (``/v1``)."""

import hashlib
import os
from fractions import Fraction
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple, Union

import cbor2
import httpx2
import requests
from iagon_insight_client import AuthenticatedClient
from iagon_insight_client.api.insight_accounts import get_accounts_stake_address
from iagon_insight_client.api.insight_addresses import (
    get_outputs_address_address,
    get_utxos_address_address,
)
from iagon_insight_client.api.insight_blocks import get_blocks_latest
from iagon_insight_client.api.insight_epochs import (
    get_epochs_latest,
    get_epochs_latest_parameters,
)
from iagon_insight_client.api.insight_governance import (
    get_governance_dreps_drep_id,
    get_governance_proposals,
)
from iagon_insight_client.api.insight_network import get_genesis, get_network
from iagon_insight_client.api.insight_pools import get_pools, get_pools_pool_id
from iagon_insight_client.api.insight_scripts import (
    get_scripts_script_hash,
    get_scripts_script_hash_cbor,
    get_scripts_script_hash_json,
)
from iagon_insight_client.api.insight_transactions import (
    get_tx_tx_hash,
    get_txs_tx_hash_cbor,
    get_txs_tx_hash_utxos,
    post_tx_evaluate,
    post_tx_submit,
)
from iagon_insight_client.models.get_governance_proposals_order import (
    GetGovernanceProposalsOrder,
)
from iagon_insight_client.models.get_outputs_address_address_order import (
    GetOutputsAddressAddressOrder,
)
from iagon_insight_client.models.post_tx_evaluate_body import PostTxEvaluateBody
from iagon_insight_client.models.post_tx_submit_body import PostTxSubmitBody
from pycardano import (
    Address,
    Asset,
    AssetName,
    DatumHash,
    DRep,
    ExecutionUnits,
    GovActionId,
    MultiAsset,
    MultiHostName,
    NativeScript,
    PlutusV1Script,
    PlutusV2Script,
    PlutusV3Script,
    PoolMetadata,
    PoolMetadataHash,
    PoolOperator,
    PoolParams,
    RawCBOR,
    Relay,
    RewardAccountHash,
    ScriptHash,
    SingleHostAddr,
    SingleHostName,
    Transaction,
    TransactionFailedException,
    TransactionId,
    TransactionInput,
    TransactionOutput,
    UTxO,
    Value,
    VerificationKeyHash,
    VrfKeyHash,
    script_hash,
)
from pycardano import Network as PyCardanoNetwork
from pycardano import ProtocolParameters as PyCardanoProtocolParameters

from pccontext.backend import ChainContext
from pccontext.backend._reference_scripts import ReferenceScripts
from pccontext.enums import DRepStatus, Era, Network, PoolStatus
from pccontext.exceptions import IagonInsightError, PoolMetadataError, UnsupportedNetworkError
from pccontext.models import (
    ChainTip,
    DRepInfo,
    GenesisParameters,
    GovActionInfo,
    ProtocolParameters,
    StakeAddressInfo,
    StakePoolInfo,
)

__all__ = ["IagonInsightChainContext"]

Script = Union[PlutusV1Script, PlutusV2Script, PlutusV3Script, NativeScript]

_BASE_URLS = {
    Network.MAINNET: "https://mainnet.insight.iagon.com",
    Network.PREPROD: "https://preprod.insight.iagon.com",
    Network.PREVIEW: "https://preview.insight.iagon.com",
}

# Every name a provider uses for a redeemer purpose, mapped to the tag name the
# PyCardano transaction builder looks execution units up by.
_REDEEMER_TAGS = {
    "spend": "spend",
    "mint": "mint",
    "cert": "certificate",
    "certificate": "certificate",
    "publish": "certificate",
    "reward": "withdrawal",
    "withdrawal": "withdrawal",
    "withdraw": "withdrawal",
    "voting": "voting",
    "vote": "voting",
    "proposing": "proposing",
    "propose": "proposing",
}

# The ledger's era for each protocol major version.
_ERA_BY_MAJOR = {
    2: Era.SHELLEY,
    3: Era.ALLEGRA,
    4: Era.MARY,
    5: Era.ALONZO,
    6: Era.ALONZO,
    7: Era.BABBAGE,
    8: Era.BABBAGE,
}


def _exact(value: Any) -> Any:
    """Turn a JSON float into the exact decimal fraction it was written as.

    Iagon sends ratios such as ``price_mem`` as JSON numbers. ``Fraction(0.0577)``
    is the binary float's value, not ``577/10000``; parsing its shortest
    ``repr`` gives back the decimal the ledger holds.
    """
    return Fraction(repr(value)) if isinstance(value, float) else value


class _Reply(NamedTuple):
    """One HTTP answer: its status, raw body, and the generated model on a 200 only."""

    status_code: int
    content: bytes
    parsed: Any
    retry_after: Optional[str] = None


class IagonInsightChainContext(ChainContext):
    """A chain context backed by `Iagon Insight <https://insight.iagon.com/>`_'s own API (``/v1``).

    .. code-block:: python

        context = IagonInsightChainContext(api_key="iagi_...", network=Network.MAINNET)

    Iagon Insight serves mainnet, preprod and preview. One key works on all
    three networks.

    Iagon's API has no committee or per-proposal vote routes, no stake
    distributions (only one pool's or DRep's stake at a time) and no pool
    operational-certificate counter, so :meth:`gov_action_votes`,
    :meth:`gov_actions_all`, :meth:`committee_member_info`,
    :meth:`committee_state`, :meth:`drep_stake_distribution`,
    :meth:`spo_stake_distribution` and :meth:`kes_period_info` raise
    :class:`NotImplementedError`.

    Args:
        api_key (Optional[str]): The Iagon Insight key (``iagi_…``). If ``None``,
            it is read from ``environment_variable``.
        network (Network): :attr:`Network.MAINNET`, :attr:`Network.PREPROD` or
            :attr:`Network.PREVIEW`.
        environment_variable (Optional[str]): Where to read the key from when
            ``api_key`` is not given. Defaults to ``IAGON_API_KEY``.
        client (Optional[AuthenticatedClient]): A pre-built generated client,
            for tests or custom transports.

    Raises:
        :class:`UnsupportedNetworkError`: When ``network`` is not mainnet, preprod or preview.
        ValueError: When no key is given or found.
    """

    page_size = 100
    """Rows asked for per page of a list."""

    max_pages = 1000
    """The most pages a list is read for; a longer list raises rather than coming back partial."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        network: Network = Network.MAINNET,
        environment_variable: Optional[str] = "IAGON_API_KEY",
        client: Optional[AuthenticatedClient] = None,
    ):
        base_url = self.base_url(network)
        self._network = network
        if client is None:
            key = api_key or (os.environ.get(environment_variable) if environment_variable else None)
            if not key:
                raise IagonInsightError(
                    f"Iagon Insight needs an API key: pass api_key or set {environment_variable or 'an environment variable'}."
                )
            client = AuthenticatedClient(base_url=base_url, token=key)
        self.client = client
        self._reference_scripts = ReferenceScripts(lambda script_hash: self._script(script_hash))
        self._genesis_param: Optional[GenesisParameters] = None
        self._protocol_param: Optional[Tuple[int, ProtocolParameters]] = None

    @staticmethod
    def base_url(network: Network) -> str:
        """The Iagon Insight base URL for ``network``.

        Raises:
            :class:`UnsupportedNetworkError`: When ``network`` is not mainnet, preprod or preview.
        """
        url = _BASE_URLS.get(network)
        if url is None:
            raise UnsupportedNetworkError(f"{network.value} (Iagon Insight serves mainnet, preprod and preview only)")
        return url

    @property
    def name(self) -> str:
        return "Iagon Insight"

    @property
    def network(self) -> PyCardanoNetwork:
        return self._network.get_network()

    # -- Requests -----------------------------------------------------------

    def _send(self, endpoint: Any, *args: Any, **kwargs: Any) -> _Reply:
        """Call one generated endpoint, parsing the body only on a 200.

        The generated parser reads every documented error status as JSON, so an
        empty or non-JSON error body (a bare 404 or 429, a proxy page) would
        raise a decode error instead of reporting the status.

        Raises:
            :class:`IagonInsightError`: When the request cannot be sent, or a 200
                body cannot be parsed.
        """
        try:
            response = self.client.get_httpx_client().request(**endpoint._get_kwargs(*args, **kwargs))
        except httpx2.HTTPError as e:
            raise IagonInsightError(f"Iagon Insight request failed: {e}") from e
        status = int(response.status_code)
        if status != 200:
            return _Reply(status, response.content, None, response.headers.get("Retry-After"))
        try:
            parsed = endpoint._build_response(client=self.client, response=response).parsed
        except (KeyError, TypeError, ValueError) as e:
            raise IagonInsightError(f"Iagon Insight returned a body that cannot be parsed: {e}") from e
        return _Reply(status, response.content, parsed)

    def _data(self, what: str, endpoint: Any, *args: Any, allow_missing: bool = False, **kwargs: Any) -> Any:
        """Call one generated endpoint and return its ``data`` as plain JSON.

        Args:
            what (str): What is being read, for error messages.
            endpoint: A generated endpoint module.
            allow_missing (bool): Return ``None`` on a 404 instead of raising.

        Raises:
            ValueError: When the call fails or the answer has no data.
        """
        response = self._send(endpoint, *args, **kwargs)
        if allow_missing and response.status_code == 404:
            return None
        parsed = response.parsed
        if response.status_code != 200 or parsed is None or not hasattr(parsed, "data"):
            raise IagonInsightError(
                f"Iagon Insight {what} failed: HTTP {int(response.status_code)} {response.content.decode(errors='replace')}",
                status_code=int(response.status_code),
                retry_after=response.retry_after,
            )
        return parsed.to_dict().get("data")

    def _page(self, what: str, endpoint: Any, *args: Any, **kwargs: Any) -> Tuple[List[Dict[str, Any]], Optional[bool]]:
        """Read one page and return its rows and whether there are more."""
        response = self._send(endpoint, *args, **kwargs)
        parsed = response.parsed
        if response.status_code != 200 or parsed is None or not hasattr(parsed, "data"):
            raise IagonInsightError(
                f"Iagon Insight {what} failed: HTTP {int(response.status_code)} {response.content.decode(errors='replace')}"
            )
        body = parsed.to_dict()
        pagination = body.get("pagination") or {}
        return list(body.get("data") or []), pagination.get("hasMore")

    def _all_pages(self, what: str, fetch: Callable[[int, int], Tuple[List[Dict[str, Any]], Optional[bool]]]):
        """Every row of an offset-paged list, until a page says there is no more."""
        rows: List[Dict[str, Any]] = []
        for page in range(max(self.max_pages, 1)):
            batch, has_more = fetch(self.page_size, page * self.page_size)
            rows.extend(batch)
            more = has_more if has_more is not None else len(batch) == self.page_size
            if not more or not batch:
                return rows
        raise IagonInsightError(
            f"Iagon Insight {what}: more than {self.max_pages} pages of {self.page_size}; "
            "refusing to return a partial list"
        )

    @staticmethod
    def _required(value: Any, what: str) -> Any:
        if value is None:
            raise IagonInsightError(f"Iagon Insight did not report {what}.")
        return value

    @staticmethod
    def _as_int(value: Any) -> Optional[int]:
        return None if value is None else int(value)

    # -- Chain state --------------------------------------------------------

    @property
    def genesis_param(self) -> GenesisParameters:
        if self._genesis_param is None:
            data = self._required(self._data("genesis", get_genesis), "genesis parameters")
            self._genesis_param = GenesisParameters.from_json({key: _exact(value) for key, value in data.items()})
        return self._genesis_param

    def _latest_epoch(self) -> Dict[str, Any]:
        return self._required(self._data("latest epoch", get_epochs_latest), "the latest epoch")

    @property
    def epoch(self) -> int:
        tip = self._latest_epoch().get("tip") or {}
        return int(self._required(tip.get("epoch"), "the latest epoch"))

    @property
    def era(self) -> Optional[Era]:
        """The era the chain is in, from the protocol version's major number."""
        major = self.protocol_param.protocol_major_version
        if major is None:
            return None
        return Era.CONWAY if major >= 9 else _ERA_BY_MAJOR.get(major)

    @property
    def chain_tip(self) -> ChainTip:
        block = self._required(self._data("latest block", get_blocks_latest), "the latest block")
        return ChainTip(
            slot=self._as_int(block.get("slot_no")),
            hash=block.get("hash"),
            block=self._as_int(block.get("block_no")),
            epoch=self._as_int(block.get("epoch_no")),
        )

    @property
    def last_block_slot(self) -> int:
        slot = self.chain_tip.slot
        if slot is None:
            raise IagonInsightError("Iagon Insight's latest block has no slot.")
        return slot

    @property
    def protocol_param(self) -> PyCardanoProtocolParameters:
        current = self.epoch
        if self._protocol_param is None or self._protocol_param[0] != current:
            self._protocol_param = (current, self.query_protocol_parameters())
        return self._protocol_param[1].to_pycardano()

    def query_protocol_parameters(self) -> ProtocolParameters:
        """The current protocol parameters, without the cache.

        The cost models are Iagon's ledger-ordered lists, which is the order the
        script data hash covers.
        """
        data = self._data("protocol parameters", get_epochs_latest_parameters, cost_models=True)
        params = self._required((data or {}).get("parameters"), "protocol parameters")
        self._required(params.get("cost_models"), "cost models")
        return ProtocolParameters.from_json({key: _exact(value) for key, value in params.items()})

    def treasury(self) -> int:
        """The current treasury balance, in lovelace."""
        data = self._data("network supply", get_network) or {}
        return int(self._required((data.get("supply") or {}).get("treasury"), "the treasury"))

    # -- Scripts and UTxOs --------------------------------------------------

    def _script(self, hash_hex: str) -> Script:
        """A reference script by hash, checked against that hash."""
        info = self._data(f"script {hash_hex}", get_scripts_script_hash, hash_hex) or {}
        script_type = str(self._required(info.get("type"), f"script {hash_hex}'s type")).lower()
        script: Script
        if script_type in ("timelock", "native"):
            value = self._data(f"script {hash_hex} JSON", get_scripts_script_hash_json, hash_hex)
            script = NativeScript.from_dict(self._required(value, f"script {hash_hex}'s JSON"))
        elif script_type in ("plutusv1", "plutusv2", "plutusv3"):
            body = self._data(f"script {hash_hex} CBOR", get_scripts_script_hash_cbor, hash_hex) or {}
            raw = bytes.fromhex(self._required(body.get("cbor"), f"script {hash_hex}'s CBOR"))
            cls = {"plutusv1": PlutusV1Script, "plutusv2": PlutusV2Script, "plutusv3": PlutusV3Script}[script_type]
            script = cls(raw)
            if str(script_hash(script)) != hash_hex.lower():
                # Some providers wrap the script bytes in one more CBOR byte string.
                try:
                    script = cls(cbor2.loads(raw))
                except Exception:
                    pass
        else:
            raise IagonInsightError(f"Iagon Insight script {hash_hex} has unknown type {script_type}")
        actual = str(script_hash(script))
        if actual != hash_hex.lower():
            raise IagonInsightError(f"Iagon Insight script hashes to {actual}, not the requested {hash_hex}")
        return script

    def _utxo(self, tx_hash: str, index: int, address: str, row: Dict[str, Any]) -> UTxO:
        what = f"UTxO {tx_hash}#{index}"
        value = row.get("value") or {}
        multi_asset = MultiAsset()
        for unit, quantity in (value.get("assets") or {}).items():
            # Units are `policy.assetName`; the asset name may be empty.
            flat = unit.replace(".", "")
            policy_id = ScriptHash(bytes.fromhex(flat[:56]))
            if policy_id not in multi_asset:
                multi_asset[policy_id] = Asset()
            multi_asset[policy_id][AssetName(bytes.fromhex(flat[56:]))] = int(quantity)
        amount = Value(int(self._required(value.get("lovelace"), f"{what}'s lovelace")), multi_asset)

        datum_hash = None
        datum = None
        datum_type = row.get("datum_type")
        if datum_type == "inline":
            datum = RawCBOR(bytes.fromhex(self._required(row.get("inline_datum"), f"{what}'s inline datum")))
        elif datum_type in ("hash", None):
            if row.get("datum_hash"):
                datum_hash = DatumHash(bytes.fromhex(row["datum_hash"]))
        else:
            raise IagonInsightError(f"Iagon Insight {what}: unknown datum_type {datum_type}")

        script = None
        if row.get("script_hash"):
            script = self._reference_scripts.read([row["script_hash"]])[row["script_hash"]]

        return UTxO(
            TransactionInput.from_primitive([tx_hash, index]),
            TransactionOutput(
                Address.from_primitive(address),
                amount=amount,
                datum_hash=datum_hash,
                datum=datum,
                script=script,
            ),
        )

    def _utxos(self, address: str) -> List[UTxO]:
        rows = self._all_pages(
            f"UTxOs of {address}",
            lambda limit, offset: self._page(
                f"UTxOs of {address}", get_utxos_address_address, address, limit=limit, offset=offset, cbor=True
            ),
        )
        # Read together here, so that `_utxo` finds them already read.
        self._reference_scripts.read(row["script_hash"] for row in rows if row.get("script_hash"))
        return [
            self._utxo(
                self._required(row.get("transaction_id"), "a UTxO's transaction_id"),
                int(self._required(row.get("output_index"), "a UTxO's output_index")),
                row.get("address") or address,
                row,
            )
            for row in rows
        ]

    def utxo(self, tx_input: TransactionInput) -> Optional[Tuple[UTxO, bool]]:
        """Resolve a single UTxO, and whether a later transaction spent it.

        Iagon reports spending only on an address's full output history, so this
        reads the transaction's outputs, then that address's outputs from the
        transaction's slot on.

        Returns:
            Optional[Tuple[UTxO, bool]]: The UTxO and whether it has been spent,
            or ``None`` when Iagon does not know the output.
        """
        tx_hash = str(tx_input.transaction_id)
        index = int(tx_input.index)
        data = self._data(
            f"UTxOs of transaction {tx_hash}", get_txs_tx_hash_utxos, tx_hash, cbor=True, allow_missing=True
        )
        if data is None:
            return None
        row = next((r for r in data.get("outputs") or [] if r.get("output_index") == index), None)
        if row is None:
            return None
        address = self._required(row.get("address"), f"output {tx_hash}#{index}'s address")
        utxo = self._utxo(tx_hash, index, address, row)
        if utxo.output.script is None:
            # Unlike an address's UTxO list, this endpoint says nothing about
            # reference scripts, so read the output from the transaction itself.
            utxo.output.script = self._script_in_transaction(tx_hash, index)
        return utxo, self._is_spent(tx_hash, index, address)

    def _script_in_transaction(self, tx_hash: str, index: int) -> Optional[Script]:
        """The reference script output ``index`` carries in the transaction's CBOR."""
        body = cbor2.loads(self.transaction_cbor(tx_hash))[0]
        outputs = body[1]
        # A failed transaction's collateral return comes after its regular outputs.
        output = outputs[index] if index < len(outputs) else body.get(16)
        # Outputs from before Babbage are arrays, which cannot hold a script.
        if not isinstance(output, Mapping) or 3 not in output:
            return None
        language, script = cbor2.loads(output[3].value)
        if language == 0:
            return NativeScript.from_primitive(script)
        plutus = {1: PlutusV1Script, 2: PlutusV2Script, 3: PlutusV3Script}.get(language)
        if plutus is None:
            raise IagonInsightError(f"Output {tx_hash}#{index} has a reference script of unknown language {language}")
        return plutus(script)

    def _is_spent(self, tx_hash: str, index: int, address: str) -> bool:
        tx = self._data(f"transaction {tx_hash}", get_tx_tx_hash, tx_hash) or {}
        slot = self._required(tx.get("slot_no"), f"transaction {tx_hash}'s slot")
        cursor: Optional[str] = None
        for _ in range(max(self.max_pages, 1)):
            response = self._send(
                get_outputs_address_address,
                address,
                limit=self.page_size,
                order=GetOutputsAddressAddressOrder.ASC,
                from_slot=cursor or str(slot),
            )
            parsed = response.parsed
            if response.status_code != 200 or parsed is None or not hasattr(parsed, "data"):
                raise IagonInsightError(f"Iagon Insight outputs of {address} failed: HTTP {int(response.status_code)}")
            body = parsed.to_dict()
            for row in body.get("data") or []:
                if row.get("tx_hash") == tx_hash and row.get("output_index") == index:
                    return row.get("spent_by") is not None
            pagination = body.get("pagination") or {}
            if pagination.get("hasMore") is not True or not pagination.get("nextCursor"):
                break
            cursor = pagination["nextCursor"]
        raise IagonInsightError(
            f"Iagon Insight has output {tx_hash}#{index} but not in the output history of {address}"
        )

    # -- Transactions -------------------------------------------------------

    def transaction_cbor(self, tx_id: Union[TransactionId, str]) -> bytes:
        """A transaction's CBOR, by hash."""
        tx_hash = str(tx_id)
        data = self._data(f"transaction {tx_hash} CBOR", get_txs_tx_hash_cbor, tx_hash) or {}
        return bytes.fromhex(self._required(data.get("cbor"), f"transaction {tx_hash}'s CBOR"))

    def submit_tx_cbor(self, cbor: Union[bytes, str]) -> str:
        """Submit a transaction.

        Returns:
            str: The transaction hash, checked against the hash of ``cbor``.

        Raises:
            :class:`TransactionFailedException`: When the submission fails, or
                Iagon reports a different transaction hash.
        """
        raw = bytes.fromhex(cbor) if isinstance(cbor, str) else cbor
        try:
            local = str(Transaction.from_cbor(raw).id)
        except Exception as e:
            raise TransactionFailedException(f"Iagon Insight submit: the CBOR is not a transaction: {e}") from e
        response = self._send(post_tx_submit, body=PostTxSubmitBody(tx=raw.hex()))
        parsed = response.parsed
        if response.status_code != 200 or parsed is None or not hasattr(parsed, "data"):
            raise TransactionFailedException(
                f"Iagon Insight submit failed: HTTP {int(response.status_code)} {response.content.decode(errors='replace')}"
            )
        echoed = (parsed.to_dict().get("data") or {}).get("tx_hash")
        if not echoed or echoed.lower() != local:
            raise TransactionFailedException(
                f"Iagon Insight submit: the provider reported transaction {echoed} for submitted transaction {local}"
            )
        return local

    def evaluate_tx_cbor(self, cbor: Union[bytes, str]) -> Dict[str, ExecutionUnits]:
        """Evaluate the execution units of each of a transaction's redeemers.

        Returns:
            Dict[str, ExecutionUnits]: Keyed ``<tag>:<index>`` as the PyCardano
            transaction builder looks them up.

        Raises:
            :class:`TransactionFailedException`: When the evaluation fails.
        """
        raw_hex = cbor if isinstance(cbor, str) else cbor.hex()
        response = self._send(post_tx_evaluate, body=PostTxEvaluateBody(tx=raw_hex))
        parsed = response.parsed
        if response.status_code != 200 or parsed is None or not hasattr(parsed, "data"):
            raise TransactionFailedException(
                f"Iagon Insight evaluation failed: HTTP {int(response.status_code)} {response.content.decode(errors='replace')}"
            )
        units: Dict[str, ExecutionUnits] = {}
        for entry in parsed.to_dict().get("data") or []:
            purpose = str(self._required(entry.get("purpose"), "an evaluation's purpose")).lower()
            tag = _REDEEMER_TAGS.get(purpose)
            if tag is None:
                raise TransactionFailedException(f"Iagon Insight evaluation: {purpose} is not a redeemer purpose")
            index = int(self._required(entry.get("index"), "an evaluation's index"))
            units[f"{tag}:{index}"] = ExecutionUnits(
                mem=int(self._required(entry.get("memory"), "an evaluation's memory")),
                steps=int(self._required(entry.get("cpu"), "an evaluation's cpu")),
            )
        return units

    # -- Stake --------------------------------------------------------------

    def stake_address_info(self, stake_address: str) -> List[StakeAddressInfo]:
        """Gets the stake address information.

        An address Iagon has never seen (a 404) gives an empty list, as with
        :class:`OgmiosChainContext` and :class:`KoiosChainContext`.

        Args:
            stake_address (str): The stake address (``stake…`` or ``stake_test…``).

        Returns:
            List[StakeAddressInfo]: The stake address information.
        """
        account = self._data(f"account {stake_address}", get_accounts_stake_address, stake_address, allow_missing=True)
        if account is None:
            return []
        return [
            StakeAddressInfo(
                active=bool(self._required(account.get("active"), "the account's active flag")),
                active_epoch=self._as_int(account.get("active_epoch")),
                address=account.get("stake_address") or stake_address,
                reward_account_balance=int(account.get("available_rewards") or 0),
                stake_delegation=account.get("pool_id"),
                delegate_representative=account.get("drep_id"),
            )
        ]

    def stake_pools(self) -> List[PoolOperator]:
        rows = self._all_pages(
            "stake pools",
            lambda limit, offset: self._page("stake pools", get_pools, limit=limit, offset=offset),
        )
        return [PoolOperator.decode(self._required(row.get("pool_id"), "a pool's pool_id")) for row in rows]

    @staticmethod
    def _relay(relay: Dict[str, Any]) -> Relay:
        port = relay.get("port")
        ipv4, ipv6, dns, dns_srv = relay.get("ipv4"), relay.get("ipv6"), relay.get("dns"), relay.get("dns_srv")
        if ipv4 or ipv6:
            return SingleHostAddr(port=port, ipv4=ipv4, ipv6=ipv6)
        if dns:
            return SingleHostName(port=port, dns_name=dns)
        if dns_srv:
            return MultiHostName(dns_name=dns_srv)
        raise IagonInsightError(f"Iagon Insight relay names no host: {relay}")

    @staticmethod
    def _pool_owner(owner: str) -> VerificationKeyHash:
        staking_part = Address.decode(owner).staking_part
        if not isinstance(staking_part, VerificationKeyHash):
            raise IagonInsightError(f"Pool owner is not a key-hash stake address: {owner}")
        return staking_part

    @staticmethod
    def _verify_pool_metadata(url: str, expected: str) -> None:
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
        except requests.RequestException as e:
            raise PoolMetadataError(f"Failed to fetch pool metadata from {url}. Error: {e}") from e
        actual = hashlib.blake2b(response.content, digest_size=32).hexdigest()
        if actual != expected:
            raise PoolMetadataError(f"Pool metadata hash mismatch for {url}: registered {expected}, computed {actual}.")

    def stake_pool_info(self, pool_id: str, strict: bool = False) -> StakePoolInfo:
        """Get a stake pool's registered parameters and stake figures.

        Args:
            pool_id (str): The pool's ID, bech32 encoded.
            strict (bool): When ``True``, the off-chain metadata is fetched and
                its hash verified, and any failure is raised.

        Raises:
            :class:`PoolMetadataError`: When ``strict`` and the metadata cannot be verified.
        """
        pool = self._required(self._data(f"pool {pool_id}", get_pools_pool_id, pool_id), f"pool {pool_id}")

        metadata = None
        url, meta_hash = pool.get("metadata_url"), pool.get("metadata_hash")
        if url or meta_hash:
            url = self._required(url, f"pool {pool_id}'s metadata_url")
            meta_hash = self._required(meta_hash, f"pool {pool_id}'s metadata_hash")
            if strict:
                self._verify_pool_metadata(url, meta_hash)
            metadata = PoolMetadata(url=url, pool_metadata_hash=PoolMetadataHash(bytes.fromhex(meta_hash)))
        elif strict:
            raise PoolMetadataError("Pool has no off-chain metadata registered, so it cannot be verified.")

        reward_account = Address.decode(self._required(pool.get("reward_account"), f"pool {pool_id}'s reward_account"))
        params = PoolParams(
            operator=PoolOperator.decode(pool_id).pool_key_hash,
            vrf_keyhash=VrfKeyHash(bytes.fromhex(self._required(pool.get("vrf_key_hash"), "vrf_key_hash"))),
            pledge=int(self._required(pool.get("pledge"), f"pool {pool_id}'s pledge")),
            cost=int(self._required(pool.get("fixed_cost"), f"pool {pool_id}'s fixed_cost")),
            margin=_exact(float(self._required(pool.get("margin"), f"pool {pool_id}'s margin"))),
            reward_account=RewardAccountHash(bytes(reward_account.to_primitive())),
            pool_owners=[self._pool_owner(owner) for owner in pool.get("owners") or []],
            relays=[self._relay(relay) for relay in pool.get("relays") or []],
            pool_metadata=metadata,
        )

        status = {
            "active": PoolStatus.REGISTERED,
            "retiring": PoolStatus.RETIRING,
            "retired": PoolStatus.RETIRED,
        }.get(str(pool.get("status") or "").lower())
        retiring_epoch = self._as_int(pool.get("retiring_epoch"))
        if status == PoolStatus.RETIRING:
            self._required(retiring_epoch, f"pool {pool_id}'s retiring_epoch")

        return StakePoolInfo(
            pool_params=params,
            live_stake=self._as_int(pool.get("live_stake")),
            active_stake=self._as_int(pool.get("active_stake")),
            status=status,
            retiring_epoch=retiring_epoch,
        )

    # -- Governance ---------------------------------------------------------

    def drep_info(self, drep: DRep) -> DRepInfo:
        """Get a DRep's registration and voting power.

        A DRep Iagon does not know (404) is reported as ``NOT_REGISTERED`` with
        zero stake. Iagon returns no anchor hash, so ``anchor`` is ``None``.
        """
        drep_id = drep.encode()
        info = self._data(f"DRep {drep_id}", get_governance_dreps_drep_id, drep_id, allow_missing=True)
        if info is None:
            return DRepInfo(drep=drep, active=False, stake=0, status=DRepStatus.NOT_REGISTERED)
        deposit = self._as_int(info.get("deposit"))
        return DRepInfo(
            drep=drep,
            active=bool(info.get("active") or False),
            anchor=None,
            deposit=deposit,
            stake=int(info.get("voting_power") or 0),
            expiry=self._as_int(info.get("active_until")),
            status=DRepStatus.RETIRED if deposit is None else DRepStatus.REGISTERED,
        )

    def _proposals(self) -> List[Dict[str, Any]]:
        return self._all_pages(
            "governance proposals",
            lambda limit, offset: self._page(
                "governance proposals",
                get_governance_proposals,
                limit=limit,
                offset=offset,
                order=GetGovernanceProposalsOrder.DESC,
            ),
        )

    def gov_action_info(self, gov_action_id: GovActionId) -> GovActionInfo:
        """Get a governance action, from its transaction, with the epochs Iagon's proposal list gives.

        Iagon has no route for one proposal, so the list is read to find it. It
        gives no epoch the action was proposed in, so ``proposed_in`` is ``None``.
        ``gov_action`` is the PyCardano action decoded from the proposing
        transaction.

        Raises:
            ValueError: When no proposal matches the identifier.
        """
        tx_hash = str(gov_action_id.transaction_id)
        index = int(gov_action_id.gov_action_index)
        row = next(
            (
                p
                for p in self._proposals()
                if str(p.get("tx_hash") or "").lower() == tx_hash and p.get("cert_index") == index
            ),
            None,
        )
        if row is None:
            raise IagonInsightError(f"Governance action {tx_hash}#{index} not found")

        tx = Transaction.from_cbor(self.transaction_cbor(gov_action_id.transaction_id))
        procedures = list(tx.transaction_body.proposal_procedures or [])
        if index >= len(procedures):
            raise IagonInsightError(f"Transaction {tx_hash} has no proposal procedure {index}")

        return GovActionInfo(
            gov_action_id=gov_action_id,
            gov_action=procedures[index].gov_action,
            proposed_in=None,
            expires_after=self._as_int(row.get("expiration_epoch")),
            ratified_epoch=self._as_int(row.get("ratified_epoch")),
            enacted_epoch=self._as_int(row.get("enacted_epoch")),
            dropped_epoch=self._as_int(row.get("dropped_epoch")),
            expired_epoch=self._as_int(row.get("expired_epoch")),
        )
