"""A chain context backed by the Nexus API by Gero (https://nexus.gerowallet.io)."""

import hashlib
import io
import json
import os
import time
from fractions import Fraction
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, TypeVar, Union, cast

import cbor2
import httpx2
import requests
from gerowallet_nexus_client import AuthenticatedClient
from gerowallet_nexus_client.api.cardano_accounts import get_account_information
from gerowallet_nexus_client.api.cardano_addresses import get_utxos_by_address
from gerowallet_nexus_client.api.cardano_blocks import get_latest_block
from gerowallet_nexus_client.api.cardano_epochs import get_latest_epoch, get_latest_epoch_parameters
from gerowallet_nexus_client.api.cardano_governance import (
    get_committee,
    get_governance_d_rep,
    get_proposal,
    get_proposal_votes,
    get_proposals,
    search_governance_d_reps,
)
from gerowallet_nexus_client.api.cardano_network import get_network_info
from gerowallet_nexus_client.api.cardano_scripts import get_script_by_hash
from gerowallet_nexus_client.api.cardano_stake_pools import get_pool_information, get_pools
from gerowallet_nexus_client.api.cardano_transactions import (
    evaluate_transaction,
    get_utxos,
    submit_transaction,
    transactions_cbor,
)
from gerowallet_nexus_client.models.committee_dto import CommitteeDto
from gerowallet_nexus_client.models.committee_member_dto import CommitteeMemberDto
from gerowallet_nexus_client.models.error_response import ErrorResponse
from gerowallet_nexus_client.models.evaluate_transaction_network import EvaluateTransactionNetwork
from gerowallet_nexus_client.models.get_account_information_network import GetAccountInformationNetwork
from gerowallet_nexus_client.models.get_committee_network import GetCommitteeNetwork
from gerowallet_nexus_client.models.get_governance_d_rep_network import GetGovernanceDRepNetwork
from gerowallet_nexus_client.models.get_latest_block_network import GetLatestBlockNetwork
from gerowallet_nexus_client.models.get_latest_epoch_network import GetLatestEpochNetwork
from gerowallet_nexus_client.models.get_latest_epoch_parameters_network import GetLatestEpochParametersNetwork
from gerowallet_nexus_client.models.get_network_info_network import GetNetworkInfoNetwork
from gerowallet_nexus_client.models.get_pool_information_network import GetPoolInformationNetwork
from gerowallet_nexus_client.models.get_pools_network import GetPoolsNetwork
from gerowallet_nexus_client.models.get_proposal_network import GetProposalNetwork
from gerowallet_nexus_client.models.get_proposal_votes_network import GetProposalVotesNetwork
from gerowallet_nexus_client.models.get_proposals_network import GetProposalsNetwork
from gerowallet_nexus_client.models.get_script_by_hash_network import GetScriptByHashNetwork
from gerowallet_nexus_client.models.get_utxos_by_address_network import GetUtxosByAddressNetwork
from gerowallet_nexus_client.models.get_utxos_network import GetUtxosNetwork
from gerowallet_nexus_client.models.gov_proposal_detail_dto import GovProposalDetailDto
from gerowallet_nexus_client.models.search_governance_d_reps_network import SearchGovernanceDRepsNetwork
from gerowallet_nexus_client.models.submit_transaction_network import SubmitTransactionNetwork
from gerowallet_nexus_client.models.transactions_cbor_network import TransactionsCborNetwork
from gerowallet_nexus_client.models.tx_evaluate_request import TxEvaluateRequest
from gerowallet_nexus_client.models.utxo_request_item import UtxoRequestItem
from gerowallet_nexus_client.types import File, Unset
from pycardano import (
    Address,
    Anchor,
    AnchorDataHash,
    Asset,
    AssetName,
    CommitteeColdCredential,
    CommitteeHotCredential,
    DatumHash,
    DRep,
    DRepKind,
    ExecutionUnits,
    GovActionId,
    MultiAsset,
    MultiHostName,
    NativeScript,
    PlutusV1Script,
    PlutusV2Script,
    PlutusV3Script,
    PoolKeyHash,
    PoolMetadata,
    PoolMetadataHash,
    PoolOperator,
    PoolParams,
    ProposalProcedure,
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
    Vote,
    VrfKeyHash,
)
from pycardano import Network as PyCardanoNetwork
from pycardano import ProtocolParameters as PyCardanoProtocolParameters
from pycardano.hash import SCRIPT_HASH_SIZE
from pycardano.plutus import script_hash

from pccontext.backend import ChainContext
from pccontext.enums import CommitteeMemberStatus, DRepStatus, Era, GovActionStatus, Network, PoolStatus
from pccontext.exceptions import NexusError, PoolMetadataError, UnsupportedNetworkError
from pccontext.models import (
    ChainTip,
    CommitteeMemberInfo,
    CommitteeStateInfo,
    CommitteeVote,
    DRepInfo,
    DRepStakeEntry,
    DRepVote,
    GenesisParameters,
    GovActionInfo,
    GovActionVotes,
    ProtocolParameters,
    SPOStakeEntry,
    StakeAddressInfo,
    StakePoolInfo,
    StakePoolVote,
)
from pccontext.models.protocol_parameters_model import CostModels

__all__ = ["NexusChainContext"]

T = TypeVar("T")

#: The one host Nexus serves every network from.
BASE_URL = "https://nexus.gerowallet.io"

#: The ``network`` query value of each network Nexus serves.
_NEXUS_NETWORKS: Dict[Network, str] = {
    Network.MAINNET: "CARDANO_MAINNET",
    Network.PREPROD: "CARDANO_PREPROD",
    Network.PREVIEW: "CARDANO_PREVIEW",
}

#: The variable each network's key is read from when none is passed.
_KEY_VARIABLES: Dict[Network, str] = {
    Network.MAINNET: "NEXUS_API_KEY",
    Network.PREPROD: "NEXUS_API_KEY_PREPROD",
    Network.PREVIEW: "NEXUS_API_KEY_PREVIEW",
}

#: Every name a provider uses for a redeemer purpose, keyed to the tag names
#: pycardano keys execution units by (``RedeemerTag.<NAME>.name.lower()``).
_REDEEMER_TAGS: Dict[str, str] = {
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

#: Nexus's concluded proposal statuses. ``LIVE`` (and ``ACTIVE``) is an open action.
_CONCLUDED_STATUSES = ("RATIFIED", "ENACTED", "DROPPED", "EXPIRED")


def _value(value: Any) -> Any:
    """A generated model field, with the client's ``UNSET`` read as ``None``."""
    return None if isinstance(value, Unset) else value


def _required(value: Any, what: str) -> Any:
    """A field that must be present, or a :class:`NexusError` naming it."""
    value = _value(value)
    if value is None:
        raise NexusError(f"Nexus {what} is missing.")
    return value


def _hex(text: str) -> str:
    """A hash Nexus sometimes sends with Postgres's ``\\x`` bytea prefix, without it."""
    return text[2:] if text.startswith("\\x") else text


def _hex_bytes(text: str, what: str) -> bytes:
    try:
        return bytes.fromhex(_hex(text))
    except ValueError as e:
        raise NexusError(f"Nexus {what} is not hex: {text!r}.") from e


def _inline_datum(utxo_cbor: bytes) -> Optional[RawCBOR]:
    """The inline datum of an ``[input, output]`` pair, byte for byte.

    Decoding a datum and encoding it again can change its bytes: a byte string
    over 64 bytes loses the chunks the ledger requires.
    """
    output = cbor2.loads(utxo_cbor)[1]
    option = output.get(2) if isinstance(output, Mapping) else None
    return RawCBOR(option[1].value) if option and option[0] == 1 else None


def _fraction(value: Union[int, float, str], what: str) -> Fraction:
    """The exact decimal a JSON number was written as, as a fraction.

    ``Fraction(0.0577)`` is the binary float's value; ``Fraction("0.0577")`` is
    ``577/10000``, the ratio the ledger holds.
    """
    try:
        return Fraction(str(value))
    except (TypeError, ValueError) as e:
        raise NexusError(f"Nexus {what} is not a number: {value!r}.") from e


def _int(value: Any, what: str) -> int:
    """An integer Nexus sends as a JSON number or as decimal text."""
    value = _required(value, what)
    try:
        number = Fraction(str(value))
    except (TypeError, ValueError) as e:
        raise NexusError(f"Nexus {what} is not an integer: {value!r}.") from e
    if number.denominator != 1:
        raise NexusError(f"Nexus {what} is not a whole number: {value!r}.")
    return int(number)


def _optional_int(value: Any, what: str) -> Optional[int]:
    return None if _value(value) is None else _int(value, what)


def _optional_anchor(url: Any, data_hash: Any, what: str) -> Optional[Anchor]:
    """An anchor from a URL and a data hash, or ``None`` when neither is given."""
    url, data_hash = _value(url) or None, _value(data_hash) or None
    if url is None and data_hash is None:
        return None
    if url is None or data_hash is None:
        raise NexusError(f"Nexus {what} has a URL or a data hash but not both.")
    return Anchor(url=url, data_hash=AnchorDataHash(_hex_bytes(data_hash, f"{what} data hash")))


def _era(protocol_major: int) -> Era:
    """The era a protocol major version belongs to."""
    if protocol_major <= 1:
        return Era.BYRON
    return {
        2: Era.SHELLEY,
        3: Era.ALLEGRA,
        4: Era.MARY,
        5: Era.ALONZO,
        6: Era.ALONZO,
        7: Era.BABBAGE,
        8: Era.BABBAGE,
    }.get(protocol_major, Era.CONWAY)


def _vote(text: Optional[str], what: str) -> Vote:
    try:
        return Vote[str(text).upper()]
    except KeyError as e:
        raise NexusError(f"{what}: unknown vote {text!r}.") from e


def _reported_status(status: Optional[str]) -> Optional[GovActionStatus]:
    """The concluded status Nexus reports, or ``None`` for an open action."""
    value = str(status or "LIVE").upper()
    return GovActionStatus(value.lower()) if value in _CONCLUDED_STATUSES else None


def _check_status(status: Optional[str]) -> None:
    """Reject a proposal status Nexus has not documented, as an unknown state."""
    if str(status or "LIVE").upper() not in ("LIVE", "ACTIVE", *_CONCLUDED_STATUSES):
        raise NexusError(f"Unknown Nexus governance action status {status!r}.")


_AnyScript = Union[PlutusV1Script, PlutusV2Script, PlutusV3Script, NativeScript]


class NexusChainContext(ChainContext):
    """A chain context backed by the `Nexus <https://nexus.gerowallet.io>`_ API by Gero.

    Every query goes through Nexus's own API with the generated
    ``gerowallet_nexus_client``. Each Nexus key belongs to one network, and every
    request names the context's network, so a key for another network fails
    with Nexus's 400 Network Mismatch instead of answering for the wrong chain.

    Nexus has no treasury route and no KES period state, so :meth:`treasury`
    and :meth:`kes_period_info` raise :class:`NotImplementedError`. Where Nexus
    answers a query only in part, the method says so:

    * :meth:`gov_action_info`, :meth:`gov_action_votes` and
      :meth:`gov_actions_all` read the action from the transaction that proposed
      it. Nexus reports a concluded action's status (ratified, enacted, dropped
      or expired) without the epoch it reached it, so the ``*_epoch`` fields
      stay ``None`` and the status is in ``reported_status``. Votes are the
      latest per voter.
    * :meth:`committee_state` and :meth:`committee_member_info` carry no hot
      credentials, because Nexus does not say whether a hot key hash is a key or
      a script. A lookup by hot key finds only a member's current hot key, and
      resignations are not reported.
    * :meth:`drep_stake_distribution` leaves out retired DReps and the
      always-abstain and always-no-confidence options.
    * :meth:`spo_stake_distribution` is active stake only, and reads every
      pool ever registered, more than 6,000 on mainnet, at 100 per request.

    Args:
        api_key (Optional[str]): The Nexus key (``nxs_…``) for ``network``. If
            ``None`` or empty, it is read from ``environment_variable``.
        network (Network): ``MAINNET``, ``PREPROD`` or ``PREVIEW``.
        environment_variable (Optional[str]): Defaults to the network's own
            variable: ``NEXUS_API_KEY``, ``NEXUS_API_KEY_PREPROD`` or
            ``NEXUS_API_KEY_PREVIEW``.
        client (Optional[AuthenticatedClient]): A pre-built generated client,
            for tests. It must already carry the key.

    Raises:
        :class:`UnsupportedNetworkError`: For any other network.
        ValueError: When no key is passed or found in the variable.
    """

    #: Rows asked for per page of a list.
    page_size: int = 100

    #: The most pages a list is read for; a longer list raises rather than
    #: coming back partial.
    max_pages: int = 1000

    api: AuthenticatedClient
    """The generated Nexus client."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        network: Network = Network.MAINNET,
        environment_variable: Optional[str] = None,
        client: Optional[AuthenticatedClient] = None,
    ):
        self._network = network
        self._nexus_network = self.nexus_network(network)
        variable = environment_variable or _KEY_VARIABLES[network]
        key = api_key or os.environ.get(variable) or None
        if not key:
            raise ValueError(f"Nexus needs an API key: pass api_key or set {variable}.")
        self.api = client or AuthenticatedClient(
            base_url=BASE_URL,
            token=key,
            auth_header_name="X-Api-Key",
            prefix="",
        )
        self._epoch_info: Optional[Any] = None
        self._genesis_param: Optional[GenesisParameters] = None
        self._protocol_param: Optional[Tuple[int, ProtocolParameters]] = None

    @staticmethod
    def base_url(network: Network) -> str:
        """The base URL for ``network``: Nexus serves every network from one host.

        Raises:
            :class:`UnsupportedNetworkError`: For a network Nexus does not serve.
        """
        NexusChainContext.nexus_network(network)
        return BASE_URL

    @staticmethod
    def nexus_network(network: Network) -> str:
        """The ``network`` query value Nexus names ``network`` by.

        Raises:
            :class:`UnsupportedNetworkError`: For a network other than mainnet,
                preprod or preview.
        """
        try:
            return _NEXUS_NETWORKS[network]
        except KeyError:
            raise UnsupportedNetworkError(f"{network.value} (Nexus serves mainnet, preprod and preview only)") from None

    @property
    def name(self) -> str:
        return "Nexus"

    @property
    def network(self) -> PyCardanoNetwork:
        return self._network.get_network()

    # -- Helpers ----------------------------------------------------------

    def _net(self, enum: Callable[[str], T]) -> T:
        """The ``network`` query value of a route: each route has its own generated type."""
        return enum(self._nexus_network)

    def _call(self, what: str, route: Any, *args: Any, **kwargs: Any) -> Any:
        """Call a generated route's ``sync_detailed`` and return its parsed 200 body.

        Raises:
            :class:`NexusError`: On a transport failure, a status other than 200
                or a body that cannot be parsed.
        """
        try:
            response = self.api.get_httpx_client().request(**route._get_kwargs(*args, **kwargs))
        except httpx2.HTTPError as e:
            raise NexusError(f"Nexus {what} failed: {e}") from e
        if response.status_code != 200:
            raise NexusError(f"Nexus {what} failed: HTTP {int(response.status_code)} {response.content[:300]!r}")
        try:
            parsed = route._build_response(client=self.api, response=response).parsed
        except (KeyError, TypeError, ValueError) as e:
            raise NexusError(f"Nexus {what} returned a body that cannot be parsed: {e}") from e
        if parsed is None or isinstance(parsed, ErrorResponse):
            raise NexusError(f"Nexus {what} failed: HTTP 200 {response.content[:300]!r}")
        return parsed

    def _status(self, route: Any, *args: Any, **kwargs: Any) -> Tuple[int, Any]:
        """Like :meth:`_call`, but return the status, and the parsed body only on 200.

        The generated parser reads a documented error status as JSON, so an
        empty or non-JSON error body (a bare 404, a proxy page) would fail to
        parse; the body of an error status is not parsed here.
        """
        try:
            response = self.api.get_httpx_client().request(**route._get_kwargs(*args, **kwargs))
        except httpx2.HTTPError as e:
            raise NexusError(f"Nexus request failed: {e}") from e
        status = int(response.status_code)
        if status != 200:
            return status, None
        try:
            return status, route._build_response(client=self.api, response=response).parsed
        except (KeyError, TypeError, ValueError) as e:
            raise NexusError(f"Nexus returned a body that cannot be parsed: {e}") from e

    def _all_pages(self, what: str, fetch: Callable[[int, int], List[T]]) -> List[T]:
        """Every row of a page-numbered list (pages count from 1), until a short page.

        Raises:
            :class:`NexusError`: When the list is longer than :attr:`max_pages`
                pages, rather than return part of it.
        """
        rows: List[T] = []
        for page in range(1, max(self.max_pages, 1) + 1):
            batch = fetch(page, self.page_size)
            rows.extend(batch)
            if len(batch) < self.page_size:
                return rows
        raise NexusError(
            f"Nexus {what}: more than {self.max_pages} pages of {self.page_size}; refusing to return a partial list."
        )

    # -- Chain state ------------------------------------------------------

    def _latest_epoch(self) -> Any:
        return self._call("latest epoch", get_latest_epoch, network=self._net(GetLatestEpochNetwork))

    @property
    def epoch(self) -> int:
        """The current epoch, read again once the cached epoch's end time has passed."""
        end_time = _value(self._epoch_info.end_time) if self._epoch_info is not None else None
        if self._epoch_info is None or end_time is None or int(time.time()) >= end_time:
            self._epoch_info = self._latest_epoch()
        return int(self._epoch_info.epoch)

    @property
    def genesis_param(self) -> GenesisParameters:
        """The network's genesis parameters, read once and cached."""
        if self._genesis_param is None:
            g = self._call("network info", get_network_info, network=self._net(GetNetworkInfoNetwork))
            slot_length = _fraction(_required(g.slot_length, "slotLength"), "slotLength")
            self._genesis_param = GenesisParameters(
                active_slots_coefficient=_fraction(
                    _required(g.active_slots_coefficient, "activeSlotsCoefficient"), "activeSlotsCoefficient"
                ),
                epoch_length=_int(g.epoch_length, "epochLength"),
                max_kes_evolutions=_int(g.max_kes_evolutions, "maxKesEvolutions"),
                max_lovelace_supply=_int(g.max_lovelace_supply, "maxLovelaceSupply"),
                network_id=self._network.value,
                network_magic=_int(g.network_magic, "networkMagic"),
                security_param=_int(g.security_param, "securityParam"),
                slot_length=int(slot_length) if slot_length.denominator == 1 else float(slot_length),
                slots_per_kes_period=_int(g.slots_per_kes_period, "slotsPerKesPeriod"),
                system_start=_int(g.system_start, "systemStart"),
                update_quorum=_int(g.update_quorum, "updateQuorum"),
            )
        return self._genesis_param

    @property
    def last_block_slot(self) -> int:
        slot = self.chain_tip.slot
        if slot is None:
            raise NexusError("Nexus latest block has no slot.")
        return slot

    @property
    def chain_tip(self) -> ChainTip:
        """The latest block. Nexus reports no era or sync progress with it."""
        block = self._call("latest block", get_latest_block, network=self._net(GetLatestBlockNetwork))
        return ChainTip(
            slot=_optional_int(block.slot, "tip slot"),
            hash=_value(block.hash_),
            block=_optional_int(block.height, "tip height"),
            epoch=_optional_int(block.epoch, "tip epoch"),
        )

    @property
    def era(self) -> Optional[Era]:
        """The era, from the current protocol major version."""
        return _era(self.protocol_parameters().protocol_major_version or 0)

    @property
    def protocol_param(self) -> PyCardanoProtocolParameters:
        return self.protocol_parameters().to_pycardano()

    def protocol_parameters(self) -> ProtocolParameters:
        """The current protocol parameters, cached for as long as the epoch lasts."""
        current = self.epoch
        if self._protocol_param is not None and self._protocol_param[0] == current:
            return self._protocol_param[1]
        value = self.query_protocol_parameters()
        self._protocol_param = (current, value)
        return value

    def query_protocol_parameters(self) -> ProtocolParameters:
        """The current protocol parameters, without the cache.

        Ratios are exact: each is the decimal Nexus wrote, as a fraction. Cost
        models come from ``costModelsRaw``, the ledger-ordered lists the script
        data hash covers.
        """
        p = self._call(
            "protocol parameters",
            get_latest_epoch_parameters,
            network=self._net(GetLatestEpochParametersNetwork),
        )

        def ratio(name: str) -> Fraction:
            return _fraction(_required(getattr(p, name), name), name)

        def share(name: str) -> float:
            return float(ratio(name))

        def whole(name: str) -> int:
            return _int(getattr(p, name), name)

        raw = _required(p.cost_models_raw, "costModelsRaw").additional_properties

        def cost_model(language: str) -> List[int]:
            if language not in raw:
                raise NexusError(f"Nexus costModelsRaw has no {language}.")
            return list(raw[language])

        ref_script_price = ratio("min_fee_ref_script_cost_per_byte")
        return ProtocolParameters(
            collateral_percent=whole("collateral_percent"),
            committee_max_term_length=whole("committee_max_term_length"),
            committee_min_size=whole("committee_min_size"),
            cost_models=CostModels(
                plutus_v1=cost_model("PlutusV1"),
                plutus_v2=cost_model("PlutusV2"),
                plutus_v3=cost_model("PlutusV3"),
            ),
            d_rep_activity=whole("drep_activity"),
            d_rep_deposit=whole("drep_deposit"),
            dvt_committee_no_confidence=share("dvt_committee_no_confidence"),
            dvt_committee_normal=share("dvt_committee_normal"),
            dvt_hard_fork_initiation=share("dvt_hard_fork_initiation"),
            dvt_motion_no_confidence=share("dvt_motion_no_confidence"),
            dvt_p_p_economic_group=share("dvt_pp_economic_group"),
            dvt_p_p_gov_group=share("dvt_pp_gov_group"),
            dvt_p_p_network_group=share("dvt_pp_network_group"),
            dvt_p_p_technical_group=share("dvt_pp_technical_group"),
            dvt_treasury_withdrawal=share("dvt_treasury_withdrawal"),
            dvt_update_to_constitution=share("dvt_update_to_constitution"),
            price_mem=ratio("price_mem"),
            price_step=ratio("price_step"),
            gov_action_deposit=whole("gov_action_deposit"),
            gov_action_lifetime=whole("gov_action_lifetime"),
            max_block_size=whole("max_block_size"),
            max_block_ex_mem=whole("max_block_ex_mem"),
            max_block_ex_steps=whole("max_block_ex_steps"),
            max_block_header_size=whole("max_block_header_size"),
            max_collateral_inputs=whole("max_collateral_inputs"),
            max_tx_ex_mem=whole("max_tx_ex_mem"),
            max_tx_ex_steps=whole("max_tx_ex_steps"),
            max_tx_size=whole("max_tx_size"),
            max_val_size=whole("max_val_size"),
            min_fee_ref_script_cost_per_byte=(
                int(ref_script_price) if ref_script_price.denominator == 1 else cast(Any, ref_script_price)
            ),
            min_pool_cost=whole("min_pool_cost"),
            monetary_expansion=ratio("rho"),
            pool_influence=ratio("a0"),
            pool_retire_max_epoch=whole("emax"),
            pvt_committee_no_confidence=share("pvt_committee_no_confidence"),
            pvt_committee_normal=share("pvt_committee_normal"),
            pvt_hard_fork_initiation=share("pvt_hard_fork_initiation"),
            pvt_motion_no_confidence=share("pvt_motion_no_confidence"),
            pvt_pp_security_group=share("pvt_pp_security_group"),
            protocol_major_version=whole("protocol_major_ver"),
            protocol_minor_version=whole("protocol_minor_ver"),
            key_deposit=whole("key_deposit"),
            pool_deposit=whole("pool_deposit"),
            pool_target_num=whole("nopt"),
            treasury_expansion=ratio("tau"),
            tx_fee_fixed=whole("min_fee_b"),
            tx_fee_per_byte=whole("min_fee_a"),
            coins_per_utxo_byte=whole("coins_per_utxo_size"),
            utxo_cost_per_byte=whole("coins_per_utxo_size"),
            extra_entropy=_value(p.extra_entropy),
            nonce=_value(p.nonce),
            epoch=self.epoch,
        )

    # -- UTxOs ------------------------------------------------------------

    def _utxos(self, address: str) -> List[UTxO]:
        """The UTxOs at ``address``, decoded from the ledger CBOR Nexus sends.

        Raises:
            :class:`NexusError`: When a row's CBOR is for another output.
        """

        def page(number: int, size: int) -> List[Any]:
            return self._call(
                f"UTxOs of {address}",
                get_utxos_by_address,
                address,
                network=self._net(GetUtxosByAddressNetwork),
                page=number,
                page_size=size,
            )

        utxos = []
        for row in self._all_pages(f"UTxOs of {address}", page):
            tx_hash = str(_required(row.tx_hash, "UTxO txHash"))
            index = _int(row.tx_index, "UTxO txIndex")
            what = f"UTxO {tx_hash}#{index}"
            # `cborHex` is the whole `[input, output]` pair as the ledger encodes it.
            cbor = _hex_bytes(_required(row.cbor_hex, f"{what} cborHex"), f"{what} cborHex")
            try:
                utxo = UTxO.from_cbor(cbor)
                datum = _inline_datum(cbor)
            except Exception as e:
                raise NexusError(f"Nexus {what} cborHex does not decode: {e}") from e
            if str(utxo.input.transaction_id) != tx_hash.lower() or utxo.input.index != index:
                raise NexusError(f"Nexus {what}: cborHex is for {utxo.input.transaction_id}#{utxo.input.index}.")
            if datum is not None:
                utxo.output.datum = datum
            utxos.append(utxo)
        return utxos

    def utxo(self, tx_input: TransactionInput) -> Optional[Tuple[UTxO, bool]]:
        """The output ``tx_input`` names, and whether a later transaction spent it.

        Returns:
            Optional[Tuple[UTxO, bool]]: The UTxO and its spent flag, or ``None``
            when Nexus does not know the output.
        """
        tx_hash = str(tx_input.transaction_id)
        index = int(tx_input.index)
        what = f"UTxO {tx_hash}#{index}"
        status, rows = self._status(
            get_utxos,
            body=[UtxoRequestItem(tx_hash=tx_hash, output_index=index)],
            network=self._net(GetUtxosNetwork),
        )
        if status == 404:
            return None
        if status != 200 or rows is None or isinstance(rows, ErrorResponse):
            raise NexusError(f"Nexus {what} failed: HTTP {status}.")
        row = next(
            (r for r in rows if _value(r.tx_hash) == tx_hash and _value(r.output_index) == index),
            None,
        )
        if row is None:
            return None

        coin = 0
        multi_asset = MultiAsset()
        for amount in _value(row.amounts) or []:
            unit = str(_required(amount.unit, f"{what} amount unit"))
            quantity = _int(amount.quantity, f"{what} {unit} quantity")
            if unit == "lovelace":
                coin = quantity
                continue
            data = _hex_bytes(unit, f"{what} asset unit")
            if not SCRIPT_HASH_SIZE <= len(data) <= SCRIPT_HASH_SIZE + 32:
                raise NexusError(f"Nexus {what}: {unit} is not a policy id and asset name.")
            policy_id = ScriptHash(data[:SCRIPT_HASH_SIZE])
            if policy_id not in multi_asset:
                multi_asset[policy_id] = Asset()
            multi_asset[policy_id][AssetName(data[SCRIPT_HASH_SIZE:])] = quantity

        inline = _value(row.inline_datum)
        data_hash = _value(row.data_hash)
        datum = RawCBOR(_hex_bytes(inline, f"{what} inline_datum")) if inline else None
        datum_hash = DatumHash(_hex_bytes(data_hash, f"{what} data_hash")) if data_hash and not inline else None

        reference_script = _value(row.reference_script_hash)
        script = self._script(reference_script) if reference_script else None

        output = TransactionOutput(
            Address.from_primitive(_required(row.owner_addr, f"{what} owner_addr")),
            amount=Value(coin, multi_asset),
            datum_hash=datum_hash,
            datum=datum,
            script=script,
        )
        return UTxO(tx_input, output), bool(_required(row.spent, f"{what} spent"))

    def _script(self, script_hash_hex: str) -> _AnyScript:
        """A reference script by hash, checked against that hash.

        Raises:
            :class:`NexusError`: When the script has an unknown type or does not
                hash to ``script_hash_hex``.
        """
        what = f"script {script_hash_hex}"
        info = self._call(what, get_script_by_hash, script_hash_hex, network=self._net(GetScriptByHashNetwork))
        script_type = str(_required(info.type_, f"{what} type")).lower()
        script: _AnyScript
        native_json = info.to_dict().get("json")
        if script_type in ("timelock", "native") and not _value(info.cbor) and native_json:
            # Nexus gives native scripts as JSON, without their CBOR. The hash check below
            # shows whether encoding it again gave the script on chain.
            script = NativeScript.from_dict(native_json)
            return self._checked_script(script, script_hash_hex)
        data = _hex_bytes(_required(info.cbor, f"{what} cbor"), f"{what} cbor")
        if script_type in ("timelock", "native"):
            script = NativeScript.from_cbor(data)
        elif script_type == "plutusv1":
            script = PlutusV1Script(data)
        elif script_type == "plutusv2":
            script = PlutusV2Script(data)
        elif script_type == "plutusv3":
            script = PlutusV3Script(data)
        else:
            raise NexusError(f"Nexus {what} has unknown type {script_type!r}.")
        return self._checked_script(script, script_hash_hex)

    @staticmethod
    def _checked_script(script: _AnyScript, script_hash_hex: str) -> _AnyScript:
        """``script``, or a :class:`NexusError` when it does not hash to ``script_hash_hex``."""
        actual = str(script_hash(script))
        if actual != script_hash_hex.lower():
            raise NexusError(f"Nexus script hashes to {actual}, not the requested {script_hash_hex}.")
        return script

    # -- Transactions -----------------------------------------------------

    def transaction_cbor(self, tx_id: Union[TransactionId, str]) -> bytes:
        """The CBOR of a transaction Nexus has seen, by its id."""
        tx_hash = str(tx_id)
        result = self._call(
            f"transaction {tx_hash} CBOR",
            transactions_cbor,
            tx_hash,
            network=self._net(TransactionsCborNetwork),
        )
        return _hex_bytes(_required(result.cbor, f"transaction {tx_hash} CBOR"), f"transaction {tx_hash} CBOR")

    def submit_tx_cbor(self, cbor: Union[bytes, str]) -> str:
        """Submit a transaction as raw CBOR, and check the id Nexus echoes back.

        Args:
            cbor (Union[bytes, str]): The serialized transaction.

        Returns:
            str: The transaction id.

        Raises:
            :class:`TransactionFailedException`: When the CBOR is not a
                transaction, Nexus refuses it, or Nexus echoes another id.
        """
        data = bytes.fromhex(cbor) if isinstance(cbor, str) else cbor
        try:
            local = str(Transaction.from_cbor(data).id)
        except Exception as e:
            raise TransactionFailedException(f"Nexus submit: the CBOR is not a transaction: {e}") from e

        # The generated route parses its 200 body as JSON; read it raw, since the
        # echoed id may come back as a JSON string or as plain text.
        kwargs = submit_transaction._get_kwargs(
            body=File(payload=io.BytesIO(data), mime_type="application/cbor"),
            network=self._net(SubmitTransactionNetwork),
        )
        try:
            response = self.api.get_httpx_client().request(**kwargs)
        except httpx2.HTTPError as e:
            raise TransactionFailedException(f"Nexus submit failed: {e}") from e
        if response.status_code != 200:
            raise TransactionFailedException(
                f"Nexus submit failed: HTTP {response.status_code} {response.content[:300]!r}"
            )
        try:
            echoed = json.loads(response.text)
        except ValueError:
            echoed = response.text
        echoed = str(echoed).strip().strip('"').strip()
        if echoed.lower() != local:
            raise TransactionFailedException(
                f"Nexus submit: the provider reported transaction {echoed} for submitted transaction {local}."
            )
        return local

    def evaluate_tx_cbor(self, cbor: Union[bytes, str]) -> Dict[str, ExecutionUnits]:
        """Evaluate the execution units each of a transaction's redeemers needs.

        Returns:
            Dict[str, ExecutionUnits]: Units keyed ``"<tag>:<index>"`` with
            pycardano's redeemer tag names.

        Raises:
            :class:`TransactionFailedException`: When Nexus cannot evaluate the
                transaction.
        """
        hex_cbor = cbor.hex() if isinstance(cbor, bytes) else cbor
        try:
            rows = self._call(
                "evaluation",
                evaluate_transaction,
                body=TxEvaluateRequest(cbor=hex_cbor),
                network=self._net(EvaluateTransactionNetwork),
            )
        except NexusError as e:
            raise TransactionFailedException(str(e)) from e

        units: Dict[str, ExecutionUnits] = {}
        for row in rows:
            purpose = str(_required(row.redeemer_tag, "evaluation redeemerTag"))
            tag = _REDEEMER_TAGS.get(purpose.lower())
            if tag is None:
                raise TransactionFailedException(f"Nexus evaluation: {purpose} is not a redeemer purpose.")
            ex_units = _required(row.ex_units, "evaluation exUnits")
            units[f"{tag}:{_int(row.index, 'evaluation index')}"] = ExecutionUnits(
                mem=_int(ex_units.mem, "evaluation mem"),
                steps=_int(ex_units.steps, "evaluation steps"),
            )
        return units

    # -- Stake ------------------------------------------------------------

    def stake_address_info(self, stake_address: str) -> List[StakeAddressInfo]:
        """A stake account, from Nexus's own ``/api/account/{stake}/info``."""
        account = self._call(
            f"account {stake_address}",
            get_account_information,
            stake_address,
            network=self._net(GetAccountInformationNetwork),
        )
        return [
            StakeAddressInfo(
                active=bool(_required(account.active, "account active")),
                active_epoch=_optional_int(account.active_epoch, "account activeEpoch"),
                address=_value(account.stake_address) or stake_address,
                delegation_deposit=_optional_int(account.deposit, "account deposit") or 0,
                reward_account_balance=_int(_value(account.withdrawable_amount) or 0, "account withdrawableAmount"),
                stake_delegation=_value(account.pool_id),
                delegate_representative=_value(account.drep_id),
            )
        ]

    def _pools(self) -> List[Any]:
        def page(number: int, size: int) -> List[Any]:
            return self._call(
                "stake pools",
                get_pools,
                network=self._net(GetPoolsNetwork),
                page=number,
                page_size=size,
            )

        return self._all_pages("stake pools", page)

    def stake_pools(self) -> List[PoolOperator]:
        """Every stake pool not retired."""
        return [
            PoolOperator.from_primitive(_required(row.pool_id_bech_32, "poolIdBech32"))
            for row in self._pools()
            if str(_value(row.pool_status) or "").lower() != "retired"
        ]

    @staticmethod
    def _relay(port: Optional[int], ipv4: Optional[str], ipv6: Optional[str], dns: Optional[str]) -> Relay:
        if ipv4 or ipv6:
            return SingleHostAddr(port=port, ipv4=ipv4, ipv6=ipv6)
        if dns and port is not None:
            return SingleHostName(port=port, dns_name=dns)
        if dns:
            return MultiHostName(dns_name=dns)
        return SingleHostAddr(port=port)

    @staticmethod
    def _verify_pool_metadata(url: str, expected: bytes) -> None:
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
        except requests.RequestException as e:
            raise PoolMetadataError(f"Failed to fetch pool metadata from {url}. Error: {e}") from e
        actual = hashlib.blake2b(response.content, digest_size=32).digest()
        if actual != expected:
            raise PoolMetadataError(
                f"Pool metadata hash mismatch for {url}: registered {expected.hex()}, computed {actual.hex()}."
            )

    def stake_pool_info(self, pool_id: str, strict: bool = False) -> StakePoolInfo:
        """A stake pool's registered parameters, stake and status.

        Args:
            pool_id (str): The pool's ID, bech32 encoded.
            strict (bool): When ``True``, the off-chain metadata is fetched and
                its hash checked, and a pool without metadata or a failed check
                raises :class:`PoolMetadataError`.

        Returns:
            StakePoolInfo: The pool's information. ``status`` is ``RETIRING``
            with ``retiring_epoch`` while a retirement is in the future.
        """
        what = f"pool {pool_id}"
        pool = self._call(what, get_pool_information, pool_id, network=self._net(GetPoolInformationNetwork))

        meta_url, meta_hash = _value(pool.meta_url), _value(pool.meta_hash)
        metadata = None
        if meta_url is not None or meta_hash is not None:
            url = str(_required(meta_url, f"{what} metaUrl"))
            digest = _hex_bytes(_required(meta_hash, f"{what} metaHash"), f"{what} metaHash")
            if strict:
                self._verify_pool_metadata(url, digest)
            metadata = PoolMetadata(url=url, pool_metadata_hash=PoolMetadataHash(digest))
        elif strict:
            raise PoolMetadataError("Pool has no off-chain metadata registered, so it cannot be verified.")

        owners = []
        for owner in _value(pool.owners) or []:
            staking_part = Address.from_primitive(owner).staking_part
            if not isinstance(staking_part, VerificationKeyHash):
                raise NexusError(f"Nexus {what} owner {owner} is not a key stake address.")
            owners.append(staking_part)

        relays = [
            self._relay(_value(r.port), _value(r.ipv4), _value(r.ipv6), _value(r.dns))
            for r in _value(pool.relays) or []
        ]

        reward_account = Address.from_primitive(_required(pool.reward_addr, f"{what} rewardAddr"))
        params = PoolParams(
            operator=PoolKeyHash(PoolOperator.from_primitive(pool_id).pool_key_hash.payload),
            vrf_keyhash=VrfKeyHash(_hex_bytes(_required(pool.vrf_key_hash, f"{what} vrfKeyHash"), "vrfKeyHash")),
            pledge=_int(pool.pledge_declared, f"{what} pledgeDeclared"),
            cost=_int(pool.fixed_cost, f"{what} fixedCost"),
            margin=_fraction(_required(pool.margin_pct, f"{what} marginPct"), f"{what} marginPct"),
            reward_account=RewardAccountHash(bytes(reward_account.to_primitive())),
            pool_owners=owners,
            relays=relays,
            pool_metadata=metadata,
        )

        # `poolStatus` is the last certificate (REGISTRATION, UPDATE,
        # RETIREMENT) on this route and a state on the list; a retirement epoch
        # says which side of it the pool is.
        status: Optional[PoolStatus]
        retiring_epoch = _optional_int(pool.retiring_epoch, f"{what} retiringEpoch")
        if retiring_epoch is not None:
            if retiring_epoch > self.epoch:
                status = PoolStatus.RETIRING
            else:
                status, retiring_epoch = PoolStatus.RETIRED, None
        else:
            status = {
                "registration": PoolStatus.REGISTERED,
                "registered": PoolStatus.REGISTERED,
                "update": PoolStatus.REGISTERED,
                "active": PoolStatus.REGISTERED,
                "retired": PoolStatus.RETIRED,
                "retirement": PoolStatus.RETIRED,
            }.get(str(_value(pool.pool_status) or "").lower())

        return StakePoolInfo(
            pool_params=params,
            live_stake=_optional_int(pool.live_stake, f"{what} liveStake"),
            active_stake=_optional_int(pool.active_stake, f"{what} activeStake"),
            status=status,
            retiring_epoch=retiring_epoch,
        )

    # -- Governance -------------------------------------------------------

    def drep_info(self, drep: DRep) -> DRepInfo:
        """A DRep's registration and voting power.

        A DRep Nexus does not know (an empty 404) is ``NOT_REGISTERED`` with no stake.
        """
        drep_id = drep.encode()
        what = f"DRep {drep_id}"
        status, info = self._status(get_governance_d_rep, drep_id, network=self._net(GetGovernanceDRepNetwork))
        if status == 404:
            return DRepInfo(drep=drep, active=False, stake=0, status=DRepStatus.NOT_REGISTERED)
        if status != 200 or info is None:
            raise NexusError(f"Nexus {what} failed: HTTP {status}.")
        reported = str(_value(info.status) or "").upper()
        active = _value(info.active)
        return DRepInfo(
            drep=drep,
            active=bool(active) if active is not None else reported == "ACTIVE",
            anchor=_optional_anchor(info.meta_url, info.meta_hash, f"{what} anchor"),
            deposit=_optional_int(info.deposit, f"{what} deposit"),
            stake=_int(_value(info.voting_power) or 0, f"{what} votingPower"),
            expiry=_optional_int(info.expires_epoch_no, f"{what} expiresEpochNo"),
            status=DRepStatus.RETIRED if reported == "RETIRED" else DRepStatus.REGISTERED,
        )

    @staticmethod
    def _path_id(gov_action_id: GovActionId) -> str:
        """A governance action id as Nexus's path takes it: ``{txHash}#{index}``."""
        return f"{gov_action_id.transaction_id}#{gov_action_id.gov_action_index}"

    def _proposal_procedure(self, gov_action_id: GovActionId, cache: Dict[str, bytes]) -> ProposalProcedure:
        """The proposal procedure of an action, from the bytes of its transaction."""
        what = f"Nexus governance action {self._path_id(gov_action_id)}"
        tx_hash = str(gov_action_id.transaction_id)
        if tx_hash not in cache:
            cache[tx_hash] = self.transaction_cbor(tx_hash)
        try:
            transaction = Transaction.from_cbor(cache[tx_hash])
        except Exception as e:
            raise NexusError(f"{what}: transaction {tx_hash} does not decode: {e}") from e
        if str(transaction.id) != tx_hash:
            raise NexusError(f"{what}: the transaction sent for {tx_hash} has another hash.")
        procedures = list(transaction.transaction_body.proposal_procedures or [])
        if gov_action_id.gov_action_index >= len(procedures):
            raise NexusError(
                f"{what}: transaction {tx_hash} has {len(procedures)} proposals, "
                f"none at index {gov_action_id.gov_action_index}."
            )
        return procedures[gov_action_id.gov_action_index]

    def _proposal(self, gov_action_id: GovActionId) -> GovProposalDetailDto:
        path_id = self._path_id(gov_action_id)
        status, detail = self._status(get_proposal, path_id, network=self._net(GetProposalNetwork))
        if status == 404:
            raise NexusError(f"Governance action {path_id} not found.")
        if status != 200 or detail is None:
            raise NexusError(f"Nexus governance action {path_id} failed: HTTP {status}.")
        return detail

    def _votes(self, gov_action_id: GovActionId) -> Tuple[List[CommitteeVote], List[DRepVote], List[StakePoolVote]]:
        """The votes on an action, one per voter.

        Nexus lists each voter's latest vote, newest first; each voter keeps the
        place of their first vote and the value of their last.
        """
        path_id = self._path_id(gov_action_id)
        what = f"Nexus votes on {path_id}"

        def page(number: int, size: int) -> List[Any]:
            result = self._call(
                f"votes on {path_id}",
                get_proposal_votes,
                path_id,
                network=self._net(GetProposalVotesNetwork),
                page=number,
                page_size=size,
            )
            return _value(result.items) or []

        rows = self._all_pages(f"votes on {path_id}", page)
        ordered = [row for _, row in sorted(enumerate(rows), key=lambda e: (_value(e[1].voted_at) or 0, -e[0]))]

        committee: List[CommitteeVote] = []
        dreps: List[DRepVote] = []
        pools: List[StakePoolVote] = []
        places: Dict[Tuple[str, Any], int] = {}

        def cast(key: Tuple[str, Any], votes: List[Any], value: Any) -> None:
            if key in places:
                votes[places[key]] = value
            else:
                places[key] = len(votes)
                votes.append(value)

        for row in ordered:
            vote = _vote(_value(row.vote), what)
            payload = _hex_bytes(_required(row.voter_hash, f"{what} voterHash"), f"{what} voterHash")
            is_script = bool(_value(row.has_script))
            role = str(_value(row.voter_role) or "").lower()
            if role == "constitutionalcommittee":
                hot = CommitteeHotCredential(ScriptHash(payload) if is_script else VerificationKeyHash(payload))
                cast(("cc", payload), committee, CommitteeVote(voter=hot, vote=vote))
            elif role == "drep":
                drep = DRep(
                    DRepKind.SCRIPT_HASH if is_script else DRepKind.VERIFICATION_KEY_HASH,
                    ScriptHash(payload) if is_script else VerificationKeyHash(payload),
                )
                cast(("drep", (is_script, payload)), dreps, DRepVote(voter=drep, vote=vote))
            elif role == "spo":
                pool_id = str(_required(row.voter_id, f"{what} voterId"))
                operator = PoolOperator.from_primitive(pool_id)
                cast(("spo", operator.pool_key_hash.payload), pools, StakePoolVote(voter=operator.encode(), vote=vote))
            else:
                raise NexusError(f"{what}: unknown voter role {_value(row.voter_role)!r}.")
        return committee, dreps, pools

    def _gov_action_votes(
        self,
        gov_action_id: GovActionId,
        status: Optional[str],
        submitted_epoch: Any,
        expires_epoch: Any,
        cache: Dict[str, bytes],
    ) -> GovActionVotes:
        _check_status(status)
        what = f"governance action {self._path_id(gov_action_id)}"
        procedure = self._proposal_procedure(gov_action_id, cache)
        committee, dreps, pools = self._votes(gov_action_id)
        return GovActionVotes(
            gov_action_id=gov_action_id,
            gov_action=procedure.gov_action,
            committee_votes=committee,
            drep_votes=dreps,
            stake_pool_votes=pools,
            deposit=procedure.deposit,
            deposit_return_addr=Address.from_primitive(bytes(procedure.reward_account)).encode(),
            anchor=procedure.anchor,
            proposed_in=_optional_int(submitted_epoch, f"{what} submittedEpoch"),
            expires_after=_optional_int(expires_epoch, f"{what} expiresEpoch"),
            reported_status=_reported_status(status),
        )

    def gov_action_info(self, gov_action_id: GovActionId) -> GovActionInfo:
        """An action, from the transaction that proposed it, with Nexus's epochs.

        Nexus gives no ratified, enacted, dropped or expired epoch, only the
        status reached, so those fields stay ``None``; a concluded action's
        status is in ``reported_status``, which ``status`` falls back to. An
        unknown status raises.

        Raises:
            :class:`NexusError`: When Nexus does not know the action, the
                transaction makes no proposal at its index, or the status is
                one Nexus has not documented.
        """
        what = f"governance action {self._path_id(gov_action_id)}"
        detail = self._proposal(gov_action_id)
        _check_status(_value(detail.status))
        procedure = self._proposal_procedure(gov_action_id, {})
        return GovActionInfo(
            gov_action_id=gov_action_id,
            gov_action=procedure.gov_action,
            proposed_in=_optional_int(detail.submitted_epoch, f"{what} submittedEpoch"),
            expires_after=_optional_int(detail.expires_epoch, f"{what} expiresEpoch"),
            reported_status=_reported_status(_value(detail.status)),
        )

    def gov_action_votes(self, gov_action_id: GovActionId) -> GovActionVotes:
        """An action and its votes, the latest per voter in the order first cast."""
        detail = self._proposal(gov_action_id)
        return self._gov_action_votes(
            gov_action_id, _value(detail.status), detail.submitted_epoch, detail.expires_epoch, {}
        )

    def gov_actions_all(self) -> List[GovActionVotes]:
        """Every governance action ever proposed, oldest first, with its votes.

        That is the list, then each action's transaction (read once per
        transaction) and votes: two requests or more per action.
        """

        def page(number: int, size: int) -> List[Any]:
            result = self._call(
                "governance proposals",
                get_proposals,
                network=self._net(GetProposalsNetwork),
                page=number,
                page_size=size,
            )
            return _value(result.items) or []

        cache: Dict[str, bytes] = {}
        results = []
        for row in self._all_pages("governance proposals", page):
            what = f"proposal {_value(row.gov_action_id) or _value(row.tx_hash) or '?'}"
            gov_action_id = GovActionId(
                transaction_id=TransactionId(_hex_bytes(_required(row.tx_hash, f"{what} txHash"), f"{what} txHash")),
                gov_action_index=_int(row.index, f"{what} index"),
            )
            votes = self._gov_action_votes(
                gov_action_id, _value(row.status), row.submitted_epoch, row.expires_epoch, cache
            )
            results.append((_value(row.slot) or 0, gov_action_id.gov_action_index, votes))
        return [votes for _, _, votes in sorted(results, key=lambda r: (r[0], r[1]))]

    # -- Constitutional committee -----------------------------------------

    def _committee(self) -> CommitteeDto:
        return self._call("committee", get_committee, network=self._net(GetCommitteeNetwork))

    @staticmethod
    def _cold_credential(member: CommitteeMemberDto, what: str) -> CommitteeColdCredential:
        payload = _hex_bytes(_required(member.hash_, f"{what} hash"), f"{what} hash")
        cred_type = str(_value(member.cred_type) or "").upper()
        if cred_type == "SCRIPTHASH":
            return CommitteeColdCredential(ScriptHash(payload))
        if cred_type in ("ADDR_KEYHASH", "KEYHASH"):
            return CommitteeColdCredential(VerificationKeyHash(payload))
        raise NexusError(f"{what}: unknown credential type {_value(member.cred_type)!r}.")

    @staticmethod
    def _member_status(expiration: Optional[int], epoch: int) -> CommitteeMemberStatus:
        """A member is active until the end of its term's last epoch."""
        if expiration is None or expiration >= epoch:
            return CommitteeMemberStatus.ACTIVE
        return CommitteeMemberStatus.EXPIRED

    def _member(
        self, member: CommitteeMemberDto, epoch: int, hot: Optional[CommitteeHotCredential] = None
    ) -> CommitteeMemberInfo:
        what = f"Nexus committee member {_value(member.hash_) or '?'}"
        expiration = _optional_int(member.expired_epoch, f"{what} expiredEpoch")
        return CommitteeMemberInfo(
            cold_credential=self._cold_credential(member, what),
            hot_credential=hot,
            expiration=expiration,
            status=self._member_status(expiration, epoch),
        )

    def committee_state(self) -> CommitteeStateInfo:
        """The current committee and its quorum.

        Nexus lists each member's hot key hashes without saying whether they are
        keys or scripts, so every ``hot_credential`` is ``None``. A member's
        status comes from its term: Nexus does not report resignations.
        """
        committee = self._committee()
        epoch = self.epoch
        numerator = _optional_int(committee.threshold_numerator, "committee threshold numerator")
        denominator = _optional_int(committee.threshold_denominator, "committee threshold denominator")
        if (numerator is None) != (denominator is None):
            raise NexusError("Nexus committee threshold has only half a fraction.")
        threshold = numerator / denominator if numerator is not None and denominator else None
        return CommitteeStateInfo(
            members=[self._member(m, epoch) for m in _value(committee.members) or []],
            threshold=threshold,
        )

    def committee_member_info(
        self,
        cold: Optional[CommitteeColdCredential] = None,
        hot: Optional[CommitteeHotCredential] = None,
    ) -> CommitteeMemberInfo:
        """A committee member by cold credential, or by its current hot key.

        A member's current hot key is the last of the hashes Nexus lists for it,
        so a hot key the member has since replaced is not found.

        Raises:
            ValueError: If neither credential is given, or no member matches.
        """
        if cold is None and hot is None:
            raise ValueError("A cold or hot committee credential must be provided.")
        committee = self._committee()
        epoch = self.epoch
        for member in _value(committee.members) or []:
            what = f"Nexus committee member {_value(member.hash_) or '?'}"
            if cold is not None and self._cold_credential(member, what) == cold:
                return self._member(member, epoch)
            hot_hashes = _value(member.hot_hashes) or []
            if hot is not None and hot_hashes and _hex(hot_hashes[-1]).lower() == hot.credential.payload.hex():
                return self._member(member, epoch, hot)
        raise ValueError("No committee member matched the given credential.")

    # -- Stake distributions ----------------------------------------------

    def drep_stake_distribution(self) -> List[DRepStakeEntry]:
        """Every registered DRep's voting power, from Nexus's DRep list.

        Retired DReps are left out. So are the always-abstain and
        always-no-confidence options: Nexus's DRep list does not have them.
        """

        def page(number: int, size: int) -> List[Any]:
            result = self._call(
                "DReps",
                search_governance_d_reps,
                network=self._net(SearchGovernanceDRepsNetwork),
                page=number,
                page_size=size,
            )
            return _value(result.items) or []

        entries = []
        for row in self._all_pages("DReps", page):
            if str(_value(row.status) or "").upper() == "RETIRED":
                continue
            what = f"DRep {_value(row.drep_id) or '?'}"
            entries.append(
                DRepStakeEntry(
                    drep=DRep.decode(_required(row.drep_id, f"{what} drepId")),
                    stake=_int(row.voting_power, f"{what} votingPower"),
                )
            )
        return entries

    def spo_stake_distribution(self) -> List[SPOStakeEntry]:
        """Every pool's active stake, from Nexus's pool list; pools with none are left out."""
        entries = []
        for row in self._pools():
            stake = _optional_int(row.active_stake, "pool activeStake")
            if not stake or stake <= 0:
                continue
            entries.append(SPOStakeEntry(pool_id=_required(row.pool_id_bech_32, "poolIdBech32"), stake=stake))
        return entries
