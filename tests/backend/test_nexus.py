"""Tests for the Nexus chain context, against Nexus responses trimmed from live preprod answers."""

import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from unittest.mock import patch

import cbor2
import httpx2
import pytest
from gerowallet_nexus_client import AuthenticatedClient
from pycardano import (
    Address,
    CommitteeColdCredential,
    CommitteeHotCredential,
    DRep,
    ExecutionUnits,
    GovActionId,
    InfoAction,
    MultiHostName,
    NativeScript,
    PlutusV2Script,
    RawCBOR,
    ScriptHash,
    SingleHostAddr,
    SingleHostName,
    TransactionFailedException,
    TransactionId,
    TransactionInput,
    VerificationKeyHash,
    Vote,
)
from pycardano import Network as PyCardanoNetwork
from pycardano.plutus import script_hash

from pccontext.backend.nexus import BASE_URL, NexusChainContext, NexusError
from pccontext.enums import CommitteeMemberStatus, DRepStatus, Era, GovActionStatus, Network, PoolStatus
from pccontext.exceptions import PoolMetadataError, UnsupportedNetworkError

DATA = Path(__file__).parent / "data" / "nexus"

ADDRESS = "addr_test1qzx0k0vpvj49rp6w9chlc54zvf08p692t5lqaddwcsneq8tf3acsk2zc7j053l8ge0snlah0zhhppkv940cx6zlucm0qt9wpy9"
TX_HASH = "c079a664e1a82176391a1a6480bfc0c6c2ef0617c0af00f3938335e57f4932e1"
SPENT_TX = "b8b97ec99e37885f301fb34cd2bf3a04f31f7b603272f59bdae9ac1944467fad"
CBOR_HEX = (
    "82825820c079a664e1a82176391a1a6480bfc0c6c2ef0617c0af00f3938335e57f4932e100825839008cfb3d8164aa51874e2e2ffc52a2"
    "625e70e8aa5d3e0eb5aec427901d698f710b2858f49f48fce8cbe13ff6ef15ee10d985abf06d0bfcc6de1a7732d3c3"
)
STAKE = "stake_test1up5c7ugt9pv0f86gln5vhcfl7mh3tmssmxz6hurdp07vdhsqxwk0l"
POOL = "pool10208t5hc4l4gll3d64d2a8mml5tjgg9k0nsjvxplt046k7pwkvc"
DREP = "drep1ygzlzlzj8r9c3zutlgh9ugqx958cwr6q704xtt9j5uf4lzsz9rwhm"
CC_HOT = "646d1b3ac94568a422b687db6c47acdf849f1674982ae4f9a494be43"
DREP_HASH = "05f17c5238cb888b8bfa2e5e2006143f870f40f3ea65acb2a7135f8a"
META_HASH = "d032d1a8e5d2daed61f5d68e5f9472fde564b18b89d1c7def4d4290fcdfad88c"

NETWORK_INFO: Dict[str, Any] = {
    "networkMagic": 1,
    "systemStart": 1654041600,
    "epochLength": 432000,
    "slotLength": 1.0,
    "slotsPerKesPeriod": 129600,
    "maxKesEvolutions": 62,
    "securityParam": 2160,
    "activeSlotsCoefficient": 0.05,
    "updateQuorum": 5,
    "maxLovelaceSupply": "45000000000000000",
}
# An end time far ahead keeps the epoch cached for the whole test.
EPOCH: Dict[str, Any] = {"epoch": 330, "startTime": 1796256000, "endTime": 99999999999}
BLOCK: Dict[str, Any] = {
    "time": 1796689860,
    "height": 5502982,
    "number": 5502982,
    "hash": "23378951e2e3a75f3bf18d0fe3c759cf53d6e88a248d45d54c2b3c96a521468a",
    "slot": 141006660,
    "epoch": 330,
    "era": "7",
    "epoch_slot": 88260,
}
UTXOS: List[Dict[str, Any]] = [
    {
        "txHash": TX_HASH,
        "txIndex": 0,
        "address": ADDRESS,
        "value": "1999819715",
        "assets": [],
        "spent": False,
        "cborHex": CBOR_HEX,
    }
]
UTXOS_BY_INPUT: List[Dict[str, Any]] = [
    {
        "tx_hash": TX_HASH,
        "output_index": 0,
        "owner_addr": ADDRESS,
        "amounts": [
            {"unit": "lovelace", "quantity": "1999819715"},
            {"unit": "a0028f350aaabe0545fdcb56b039bfb08e4bb4d8c4d7c3c7d481c235484f534b59", "quantity": "42"},
        ],
        "inline_datum": "d87980",
        "spent": False,
    },
    {
        "tx_hash": SPENT_TX,
        "output_index": 0,
        "owner_addr": ADDRESS,
        "amounts": [{"unit": "lovelace", "quantity": "3000000000"}],
        "data_hash": "923918e403bf43c34b4ef6b48eb2ee04babed17320d8d1b9ff9ad086e86f44ec",
        "spent": True,
        "consumed_by_tx": TX_HASH,
    },
]
ACCOUNT: Dict[str, Any] = {
    "active": True,
    "registered": True,
    "activeEpoch": 329,
    "controlledAmount": "2997458925",
    "withdrawableAmount": "1234567",
    "poolId": POOL,
    "drepId": None,
    "stakeAddress": STAKE,
    "deposit": "2000000",
}
POOLS: List[Dict[str, Any]] = [
    {"poolIdBech32": POOL, "poolStatus": "registered"},
    {"poolIdBech32": "pool1pu5jlj4q9w9jlxeu370a3c9myx47md5j5m2str0naunn2q3lkdy", "poolStatus": "retired"},
]
POOL_DETAIL: Dict[str, Any] = {
    "poolIdBech32": POOL,
    "poolIdHex": "7a9e75d2f8afea8ffe2dd55aae9f7bfd172420b67ce126183f5bebab",
    "poolStatus": "UPDATE",
    "activeEpochNo": 46,
    "marginPct": 0.75,
    "fixedCost": 340000000,
    "pledgeDeclared": 29950000000,
    "rewardAddr": "stake_test1upw8urwa89h677fdp8dwcu5lsdc0jf0m5gsjf4qvdu09ehqycx365",
    "owners": ["stake_test1urecmm5ryx2depyp78fag2xtga2qwdvjax2f7jsznux73kqyqpk9r"],
    "relays": [
        {"ipv4": None, "ipv6": None, "dns": "foghorn.lbcrypt.com", "port": 9505},
        {"ipv4": "198.51.100.4", "ipv6": None, "dns": None, "port": 3001},
    ],
    "metaUrl": "https://www.lbcrypt.com/json/LBCT2.json",
    "metaHash": "\\x" + META_HASH,
    "vrfKeyHash": "d32040ff9a2dc730da9beb39e8d7ee8dae1a8fe06d2735c367b092b5f6c0c0d0",
    "liveStake": 1000000,
    "activeStake": 900000,
}
DREP_INFO: Dict[str, Any] = {
    "drepId": DREP,
    "status": "ACTIVE",
    "active": True,
    "votingPower": 400697542339535,
    "deposit": 500000000,
    "expiresEpochNo": 340,
    "metaUrl": "https://example.com/drep.jsonld",
    "metaHash": "ff1d057de43f4f58adda2a31db958d3a8caf6982f44175116deb5cfa5b854912",
}
PROPOSALS: Dict[str, Any] = {
    "items": [
        {
            "txHash": TX_HASH,
            "index": 0,
            "slot": 140301482,
            "type": "INFO_ACTION",
            "status": "LIVE",
            "deposit": 1000000000,
            "submittedEpoch": 328,
            "expiresEpoch": 335,
        }
    ],
    "page": 1,
    "pageSize": 100,
    "total": 1,
}


def proposal(status: str = "LIVE") -> Dict[str, Any]:
    """The preprod info action the transaction fixture makes."""
    return {
        "govActionId": f"{TX_HASH}#0",
        "txHash": TX_HASH,
        "index": 0,
        "type": "INFO_ACTION",
        "status": status,
        "deposit": 1000000000,
        "returnAddress": STAKE,
        "submittedEpoch": 328,
        "expiresEpoch": 335,
        "govAction": {"type": "INFO_ACTION"},
    }


# Newest first, as Nexus lists them; a repeat must still keep one vote per voter.
VOTES: Dict[str, Any] = {
    "items": [
        {
            "voterRole": "DRep",
            "voterHash": DREP_HASH,
            "drepId": DREP,
            "vote": "No",
            "votedAt": 300,
            "hasScript": False,
            "voterId": DREP,
        },
        {
            "voterRole": "SPO",
            "voterHash": "7a9e75d2f8afea8ffe2dd55aae9f7bfd172420b67ce126183f5bebab",
            "vote": "Abstain",
            "votedAt": 200,
            "hasScript": False,
            "voterId": POOL,
        },
        {
            "voterRole": "ConstitutionalCommittee",
            "voterHash": CC_HOT,
            "vote": "Yes",
            "votedAt": 150,
            "hasScript": True,
            "committeeColdHash": "1980dbf1ad624b0cb5410359b5ab14d008561994a6c2b6c53fabec00",
        },
        {
            "voterRole": "DRep",
            "voterHash": DREP_HASH,
            "drepId": DREP,
            "vote": "Yes",
            "votedAt": 100,
            "hasScript": False,
            "voterId": DREP,
        },
    ],
    "page": 1,
    "pageSize": 100,
    "total": 4,
}
COMMITTEE: Dict[str, Any] = {
    "thresholdNumerator": 2,
    "thresholdDenominator": 3,
    "members": [
        {
            "hash": "1980dbf1ad624b0cb5410359b5ab14d008561994a6c2b6c53fabec00",
            "credType": "SCRIPTHASH",
            "startEpoch": 229,
            "expiredEpoch": 372,
            "hotHashes": [CC_HOT],
        },
        {
            "hash": "84aebcfd3e00d0f87af918fc4b5e00135f407e379893df7e7d392c6a",
            "credType": "SCRIPTHASH",
            "startEpoch": 229,
            "expiredEpoch": 372,
            "hotHashes": [
                "4a8227024748d7ff9d52cb0ed38b715b8c41833ddfd13c0ddca93d76",
                "2ea7a78eb914d988b9d368ed88906f3bc9fc5421667dea6a366710ec",
            ],
        },
        {
            "hash": "0af99047bc90e0d9073467548a19a85089b766e73eb807748a2ad361",
            "credType": "ADDR_KEYHASH",
            "startEpoch": 200,
            "expiredEpoch": 320,
        },
    ],
}
DREPS: Dict[str, Any] = {
    "items": [
        {"drepId": DREP, "drepType": "ADDR_KEYHASH", "status": "ACTIVE", "votingPower": 400697542339535},
        {
            "drepId": "drep1yg3j4dkpz3j0eh4e9d5l3uy43sf5ndz2wv4c2fywgdcu4wsjmj5wp",
            "drepType": "ADDR_KEYHASH",
            "status": "INACTIVE",
            "votingPower": 60605456997549,
        },
        {
            "drepId": "drep1ygucyyfvzezxu5993n0ls25tfp5f5lvfxavmcl3s58jwsmgkgwmfz",
            "drepType": "ADDR_KEYHASH",
            "status": "RETIRED",
            "votingPower": 0,
        },
    ],
    "page": 1,
    "pageSize": 100,
    "total": 3,
}
EVALUATION: List[Dict[str, Any]] = [
    {"redeemerTag": "SPEND", "index": 0, "exUnits": {"mem": 1700, "steps": 476468}},
    {"redeemerTag": "MINT", "index": 1, "exUnits": {"mem": 20, "steps": 30}},
]


def load(name: str) -> Any:
    return json.loads((DATA / f"{name}.json").read_text())


def transaction_cbor() -> bytes:
    return bytes.fromhex(load("transaction-cbor")["cbor"])


# A response: a JSON body with status 200, or a full httpx response.
Answer = Any

#: (method, raw-path pattern, route name)
ROUTES: List[Tuple[str, str, str]] = [
    ("GET", r"/api/network/info", "network_info"),
    ("GET", r"/api/epoch/latest", "epoch"),
    ("GET", r"/api/epoch/latest/parameters", "parameters"),
    ("GET", r"/api/blocks/latest", "block"),
    ("GET", r"/api/addresses/[^/]+/utxos", "utxos"),
    ("POST", r"/api/transactions/utxos", "utxos_by_input"),
    ("GET", r"/api/scripts/[^/]+", "script"),
    ("GET", r"/api/transactions/[^/]+/cbor", "transaction_cbor"),
    ("POST", r"/api/transactions/submit", "submit"),
    ("POST", r"/api/transactions/evaluate", "evaluate"),
    ("GET", r"/api/account/[^/]+/info", "account"),
    ("GET", r"/api/pools", "pools"),
    ("GET", r"/api/pools/[^/]+", "pool"),
    ("GET", r"/api/governance/dreps", "dreps"),
    ("GET", r"/api/governance/dreps/[^/]+", "drep"),
    ("GET", r"/api/governance/proposals", "proposals"),
    ("GET", r"/api/governance/proposals/[^/]+", "proposal"),
    ("GET", r"/api/governance/proposals/[^/]+/votes", "votes"),
    ("GET", r"/api/governance/committee", "committee"),
]


def default_answers() -> Dict[str, Answer]:
    return {
        "network_info": NETWORK_INFO,
        "epoch": EPOCH,
        "parameters": load("parameters"),
        "block": BLOCK,
        "utxos": UTXOS,
        "utxos_by_input": UTXOS_BY_INPUT,
        "transaction_cbor": load("transaction-cbor"),
        "submit": TX_HASH,
        "evaluate": EVALUATION,
        "account": ACCOUNT,
        "pools": POOLS,
        "pool": POOL_DETAIL,
        "drep": DREP_INFO,
        "dreps": DREPS,
        "proposals": PROPOSALS,
        "proposal": proposal(),
        "votes": VOTES,
        "committee": COMMITTEE,
    }


class FakeNexus:
    """Answers each request by route, and records it with its route name."""

    def __init__(self, overrides: Optional[Dict[str, Answer]] = None) -> None:
        self.answers = {**default_answers(), **(overrides or {})}
        self.requests: List[Tuple[str, httpx2.Request]] = []

    def route(self, request: httpx2.Request) -> str:
        path = request.url.raw_path.decode().split("?")[0]
        for method, pattern, name in ROUTES:
            if request.method == method and re.fullmatch(pattern, path):
                return name
        raise AssertionError(f"unrouted request {request.method} {path}")

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        name = self.route(request)
        request.read()
        self.requests.append((name, request))
        answer = self.answers[name]
        if callable(answer):
            answer = answer(request)
        if isinstance(answer, httpx2.Response):
            return answer
        return httpx2.Response(200, json=answer)

    def first(self, name: str) -> httpx2.Request:
        return next(request for route, request in self.requests if route == name)

    def count(self, name: str) -> int:
        return sum(1 for route, _ in self.requests if route == name)


def make(
    overrides: Optional[Dict[str, Answer]] = None, network: Network = Network.PREPROD
) -> Tuple[NexusChainContext, FakeNexus]:
    nexus = FakeNexus(overrides)
    client = AuthenticatedClient(
        base_url=NexusChainContext.base_url(network),
        token="nxs_fake",
        auth_header_name="X-Api-Key",
        prefix="",
        httpx_args={"transport": httpx2.MockTransport(nexus)},
    )
    return NexusChainContext(api_key="nxs_fake", network=network, client=client), nexus


@pytest.fixture
def context() -> Tuple[NexusChainContext, FakeNexus]:
    return make()


def info_action() -> GovActionId:
    return GovActionId(transaction_id=TransactionId(bytes.fromhex(TX_HASH)), gov_action_index=0)


# -- Construction ------------------------------------------------------------


class TestConstruction:
    def test_one_host_for_every_cardano_network(self):
        for network in (Network.MAINNET, Network.PREPROD, Network.PREVIEW):
            assert NexusChainContext.base_url(network) == BASE_URL == "https://nexus.gerowallet.io"

    @pytest.mark.parametrize("network", [Network.GUILDNET, Network.SANCHONET, Network.CUSTOM])
    def test_other_networks_are_refused(self, network):
        with pytest.raises(UnsupportedNetworkError):
            NexusChainContext.base_url(network)
        with pytest.raises(UnsupportedNetworkError):
            NexusChainContext(api_key="nxs_fake", network=network)

    def test_a_missing_key_raises_before_any_request(self, monkeypatch):
        monkeypatch.delenv("PCCONTEXT_TEST_UNSET", raising=False)
        with pytest.raises(ValueError, match="PCCONTEXT_TEST_UNSET"):
            NexusChainContext(api_key="", network=Network.PREVIEW, environment_variable="PCCONTEXT_TEST_UNSET")

    @pytest.mark.parametrize(
        ("network", "variable"),
        [
            (Network.MAINNET, "NEXUS_API_KEY"),
            (Network.PREPROD, "NEXUS_API_KEY_PREPROD"),
            (Network.PREVIEW, "NEXUS_API_KEY_PREVIEW"),
        ],
    )
    def test_each_network_reads_its_own_key_variable(self, monkeypatch, network, variable):
        for name in ("NEXUS_API_KEY", "NEXUS_API_KEY_PREPROD", "NEXUS_API_KEY_PREVIEW"):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(ValueError, match=variable):
            NexusChainContext(network=network)
        monkeypatch.setenv(variable, "nxs_from_env")
        assert NexusChainContext(network=network).api.token == "nxs_from_env"

    def test_a_named_variable_overrides_the_default(self, monkeypatch):
        monkeypatch.setenv("MY_NEXUS_KEY", "nxs_named")
        context = NexusChainContext(network=Network.PREPROD, environment_variable="MY_NEXUS_KEY")
        assert context.api.token == "nxs_named"

    def test_the_key_is_sent_in_x_api_key_without_a_prefix(self):
        context = NexusChainContext(api_key="nxs_key", network=Network.PREVIEW)
        assert context.api.token == "nxs_key"
        assert context.api.auth_header_name == "X-Api-Key"
        assert context.api.prefix == ""
        assert context.api.get_httpx_client().headers["X-Api-Key"] == "nxs_key"

    def test_name_type_and_network(self):
        preprod, nexus = make()
        mainnet, main_nexus = make(network=Network.MAINNET)
        assert preprod.name == "Nexus"
        assert preprod.network == PyCardanoNetwork.TESTNET
        assert mainnet.network == PyCardanoNetwork.MAINNET
        assert preprod.epoch == 330
        assert mainnet.epoch == 330
        assert nexus.first("epoch").url.params["network"] == "CARDANO_PREPROD"
        assert main_nexus.first("epoch").url.params["network"] == "CARDANO_MAINNET"
        assert nexus.first("epoch").headers["X-Api-Key"] == "nxs_fake"


# -- Chain state -------------------------------------------------------------


class TestChainState:
    def test_genesis_parameters(self, context):
        chain, nexus = context
        genesis = chain.genesis_param
        assert genesis.network_magic == 1
        assert genesis.system_start == 1654041600
        assert genesis.slot_length == 1
        assert genesis.active_slots_coefficient == Fraction(1, 20)
        assert genesis.max_lovelace_supply == 45_000_000_000_000_000
        assert genesis.epoch_length == 432000
        assert genesis.network_id == "preprod"
        assert chain.genesis_param is genesis
        assert nexus.count("network_info") == 1

    def test_epoch_is_cached_until_its_end_time(self):
        chain, nexus = make()
        assert chain.epoch == 330
        assert chain.epoch == 330
        assert nexus.count("epoch") == 1

        ended, ended_nexus = make({"epoch": {"epoch": 331, "endTime": 1}})
        assert ended.epoch == 331
        assert ended.epoch == 331
        assert ended_nexus.count("epoch") == 2

    def test_tip_and_last_block_slot(self, context):
        chain, _ = context
        tip = chain.chain_tip
        assert tip.block == 5_502_982
        assert tip.slot == 141_006_660
        assert tip.epoch == 330
        assert tip.hash == BLOCK["hash"]
        assert tip.era is None
        assert chain.last_block_slot == 141_006_660

    def test_a_tip_without_a_slot_raises(self):
        chain, _ = make({"block": {"hash": "00"}})
        with pytest.raises(NexusError, match="no slot"):
            _ = chain.last_block_slot

    def test_protocol_parameters_are_exact_with_ledger_ordered_cost_models(self, context):
        chain, _ = context
        params = chain.protocol_parameters()
        assert params.price_mem == Fraction(577, 10_000)
        assert params.price_step == Fraction(721, 10_000_000)
        assert params.monetary_expansion == Fraction(3, 1000)
        assert params.pool_influence == Fraction(3, 10)
        assert params.treasury_expansion == Fraction(1, 5)
        assert params.key_deposit == 2_000_000
        assert params.protocol_major_version == 11
        assert params.collateral_percent == 150
        assert params.max_tx_ex_mem == 17_500_000
        assert params.coins_per_utxo_byte == 4310
        assert params.min_fee_ref_script_cost_per_byte == 15
        assert params.pool_target_num == 500
        assert params.epoch == 330
        raw = load("parameters")["costModelsRaw"]
        assert params.cost_models.plutus_v1 == raw["PlutusV1"]
        assert len(params.cost_models.plutus_v1) == 332
        assert len(params.cost_models.plutus_v3) == 350
        assert params.cost_models.plutus_v3[0] == 100_788

        pycardano_params = chain.protocol_param
        assert pycardano_params.min_fee_coefficient == 44
        assert pycardano_params.min_fee_constant == 155381
        assert pycardano_params.price_mem == Fraction(577, 10_000)
        assert pycardano_params.coins_per_utxo_byte == 4310
        assert list(pycardano_params.cost_models["PlutusV3"].values())[0] == 100_788

    def test_protocol_parameters_are_cached_per_epoch(self, context):
        chain, nexus = context
        chain.protocol_parameters()
        chain.protocol_param
        assert nexus.count("parameters") == 1
        chain.query_protocol_parameters()
        assert nexus.count("parameters") == 2

    def test_missing_cost_models_raise(self):
        params = load("parameters")
        del params["costModelsRaw"]["PlutusV3"]
        chain, _ = make({"parameters": params})
        with pytest.raises(NexusError, match="PlutusV3"):
            chain.protocol_parameters()

    def test_a_missing_parameter_raises(self):
        params = load("parameters")
        del params["minFeeA"]
        chain, _ = make({"parameters": params})
        with pytest.raises(NexusError, match="min_fee_a"):
            chain.protocol_parameters()

    def test_era_from_protocol_major(self, context):
        chain, _ = context
        assert chain.era == Era.CONWAY

    @pytest.mark.parametrize(
        ("major", "era"),
        [(1, Era.BYRON), (2, Era.SHELLEY), (4, Era.MARY), (6, Era.ALONZO), (8, Era.BABBAGE), (12, Era.CONWAY)],
    )
    def test_era_mapping(self, major, era):
        params = load("parameters")
        params["protocolMajorVer"] = major
        chain, _ = make({"parameters": params})
        assert chain.era == era

    def test_an_error_status_raises(self):
        chain, _ = make({"epoch": httpx2.Response(500, json={"error": "boom"})})
        with pytest.raises(NexusError, match="HTTP 500"):
            _ = chain.epoch

    def test_a_network_mismatch_raises(self):
        chain, _ = make({"block": httpx2.Response(400, json={"error": "Network Mismatch"})})
        with pytest.raises(NexusError, match="HTTP 400"):
            _ = chain.chain_tip

    def test_a_transport_failure_raises(self):
        def fail(request):
            raise httpx2.ConnectError("down", request=request)

        chain, _ = make({"epoch": fail})
        with pytest.raises(NexusError, match="down"):
            _ = chain.epoch


# -- UTxOs -------------------------------------------------------------------


class TestUtxos:
    def test_address_utxos_decode_from_the_ledger_cbor(self, context):
        chain, nexus = context
        utxos = chain.utxos(ADDRESS)
        assert len(utxos) == 1
        assert str(utxos[0].input.transaction_id) == TX_HASH
        assert utxos[0].output.amount.coin == 1_999_819_715
        assert str(utxos[0].output.address) == ADDRESS
        request = nexus.first("utxos")
        assert request.url.params["page"] == "1"
        assert request.url.params["pageSize"] == "100"
        assert request.url.params["network"] == "CARDANO_PREPROD"

    @pytest.mark.parametrize(
        "datum",
        ["d87980", "d8799f5f5840" + "ab" * 64 + "41cdffff"],
        ids=["short", "chunked"],
    )
    def test_address_utxos_keep_inline_datum_bytes(self, datum):
        """Re-encoding a datum would join the 64-byte chunks the ledger requires."""
        tx_input, (address, coin) = cbor2.loads(bytes.fromhex(CBOR_HEX))
        output = {0: address, 1: coin, 2: [1, cbor2.CBORTag(24, bytes.fromhex(datum))]}
        row = {"txHash": TX_HASH, "txIndex": 0, "cborHex": cbor2.dumps([tx_input, output]).hex()}
        chain, _ = make({"utxos": [row]})
        (utxo,) = chain.utxos(ADDRESS)
        assert utxo.output.datum == RawCBOR(bytes.fromhex(datum))
        assert utxo.output.datum_hash is None
        assert datum in utxo.output.to_cbor_hex()

    def test_a_utxo_whose_cbor_is_for_another_output_is_refused(self):
        chain, _ = make({"utxos": [{"txHash": SPENT_TX, "txIndex": 0, "cborHex": CBOR_HEX}]})
        with pytest.raises(NexusError, match="cborHex is for"):
            chain.utxos(ADDRESS)

    def test_a_utxo_without_cbor_raises(self):
        chain, _ = make({"utxos": [{"txHash": TX_HASH, "txIndex": 0}]})
        with pytest.raises(NexusError, match="cborHex"):
            chain.utxos(ADDRESS)

    def test_bad_cbor_raises(self):
        chain, _ = make({"utxos": [{"txHash": TX_HASH, "txIndex": 0, "cborHex": "ff00"}]})
        with pytest.raises(NexusError, match="does not decode"):
            chain.utxos(ADDRESS)

    def test_lists_are_read_page_by_page_until_a_short_page(self):
        row = UTXOS[0]

        def pages(request):
            page = int(request.url.params["page"])
            return httpx2.Response(200, json=[row] * (100 if page < 3 else 5))

        chain, nexus = make({"utxos": pages})
        assert len(chain.utxos(ADDRESS)) == 205
        assert nexus.count("utxos") == 3

    def test_a_list_longer_than_max_pages_raises(self):
        chain, _ = make({"utxos": lambda request: httpx2.Response(200, json=[UTXOS[0]] * 100)})
        chain.max_pages = 2
        with pytest.raises(NexusError, match="more than 2 pages"):
            chain.utxos(ADDRESS)

    def test_utxo_reads_the_output_and_its_spent_flag_in_one_call(self, context):
        chain, nexus = context
        unspent = TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0)
        found = chain.utxo(unspent)
        assert found is not None
        utxo, spent = found
        assert spent is False
        assert utxo.output.amount.coin == 1_999_819_715
        assert len(utxo.output.amount.multi_asset) == 1
        policy = ScriptHash(bytes.fromhex("a0028f350aaabe0545fdcb56b039bfb08e4bb4d8c4d7c3c7d481c235"))
        assert list(utxo.output.amount.multi_asset[policy].values()) == [42]
        assert utxo.output.datum is not None
        assert utxo.output.datum_hash is None
        assert TX_HASH in nexus.first("utxos_by_input").content.decode()

        spent_input = TransactionInput(TransactionId(bytes.fromhex(SPENT_TX)), 0)
        found = chain.utxo(spent_input)
        assert found is not None
        assert found[1] is True
        assert found[0].output.datum_hash is not None

    def test_utxo_is_none_when_nexus_does_not_know_it(self):
        unspent = TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0)
        empty, _ = make({"utxos_by_input": []})
        assert empty.utxo(unspent) is None
        missing, _ = make({"utxos_by_input": httpx2.Response(404)})
        assert missing.utxo(unspent) is None
        other_index = TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 7)
        assert make()[0].utxo(other_index) is None

    def test_utxo_failure_raises(self):
        chain, _ = make({"utxos_by_input": httpx2.Response(500, json={})})
        with pytest.raises(NexusError, match="HTTP 500"):
            chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))

    def test_a_bad_asset_unit_raises(self):
        rows = [dict(UTXOS_BY_INPUT[0], amounts=[{"unit": "abcd", "quantity": "1"}])]
        chain, _ = make({"utxos_by_input": rows})
        with pytest.raises(NexusError, match="not a policy id"):
            chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))

    def _with_script(self, script_type: str, cbor: bytes, digest: str, **extra: Any) -> NexusChainContext:
        rows = [dict(UTXOS_BY_INPUT[0], reference_script_hash=digest)]
        script = {"hash": digest, "type": script_type, **({"cbor": cbor.hex()} if cbor else {}), **extra}
        chain, _ = make({"utxos_by_input": rows, "script": script})
        return chain

    def test_reference_scripts_are_checked_against_their_hash(self):
        plutus = PlutusV2Script(bytes.fromhex("4e4d01000033222220051200120011"))
        digest = str(script_hash(plutus))
        chain = self._with_script("plutusV2", bytes(plutus), digest)
        found = chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))
        assert found is not None
        assert found[0].output.script == plutus

        native = NativeScript.from_dict(
            {"type": "sig", "keyHash": "0af99047bc90e0d9073467548a19a85089b766e73eb807748a2ad361"}
        )
        chain = self._with_script("timelock", native.to_cbor(), str(script_hash(native)))
        found = chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))
        assert found is not None
        assert found[0].output.script == native

    def test_native_reference_script_arrives_as_json(self):
        """Nexus's own shape: ``native``, with ``json`` and no ``cbor``."""
        spent_input = TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0)
        key = "b4e349518ac0cc027dfd8d362bda1edc2803b5184b032c0fa17faca5"
        digest = "d09ef3041b6ad44c3a3371fe442ed0a147cff414582e0fe7f9caa9c1"
        native = {"type": "all", "scripts": [{"type": "sig", "keyHash": key}, {"type": "before", "slot": 142419554}]}
        chain = self._with_script("native", b"", digest, json=native)
        assert str(script_hash(chain.utxo(spent_input)[0].output.script)) == digest
        with pytest.raises(NexusError, match="hashes to"):
            self._with_script("native", b"", "00" * 28, json=native).utxo(spent_input)

    def test_a_script_that_hashes_elsewhere_is_refused(self):
        plutus = PlutusV2Script(bytes.fromhex("4e4d01000033222220051200120011"))
        chain = self._with_script("plutusV2", bytes(plutus), "00" * 28)
        with pytest.raises(NexusError, match="hashes to"):
            chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))

    def test_an_unknown_script_type_is_refused(self):
        chain = self._with_script("plutusV9", b"\x01", "00" * 28)
        with pytest.raises(NexusError, match="unknown type"):
            chain.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 0))


# -- Transactions ------------------------------------------------------------


class TestTransactions:
    def test_transaction_cbor(self, context):
        chain, _ = context
        assert chain.transaction_cbor(TransactionId(bytes.fromhex(TX_HASH))) == transaction_cbor()

    def test_submit_sends_cbor_and_checks_the_echoed_hash(self, context):
        chain, nexus = context
        cbor = transaction_cbor()
        assert chain.submit_tx_cbor(cbor) == TX_HASH
        assert chain.submit_tx_cbor(cbor.hex()) == TX_HASH
        request = nexus.first("submit")
        assert request.headers["Content-Type"] == "application/cbor"
        assert request.content == cbor
        assert request.url.params["network"] == "CARDANO_PREPROD"

    def test_submit_accepts_a_plain_text_echo(self):
        chain, _ = make({"submit": httpx2.Response(200, text=TX_HASH)})
        assert chain.submit_tx_cbor(transaction_cbor()) == TX_HASH

    def test_submit_refuses_another_echoed_hash(self):
        chain, _ = make({"submit": SPENT_TX})
        with pytest.raises(TransactionFailedException, match="reported transaction"):
            chain.submit_tx_cbor(transaction_cbor())

    def test_submit_refuses_cbor_that_is_not_a_transaction(self, context):
        chain, nexus = context
        with pytest.raises(TransactionFailedException, match="not a transaction"):
            chain.submit_tx_cbor(b"\x01")
        assert nexus.count("submit") == 0

    def test_submit_failure_raises(self):
        chain, _ = make({"submit": httpx2.Response(400, json={"error": "BadInputsUTxO"})})
        with pytest.raises(TransactionFailedException, match="HTTP 400"):
            chain.submit_tx_cbor(transaction_cbor())

    def test_submit_transport_failure_raises(self):
        def fail(request):
            raise httpx2.ConnectError("down", request=request)

        chain, _ = make({"submit": fail})
        with pytest.raises(TransactionFailedException, match="down"):
            chain.submit_tx_cbor(transaction_cbor())

    def test_evaluation_keys_each_redeemer_by_tag_and_index(self, context):
        chain, nexus = context
        units = chain.evaluate_tx_cbor(bytes([0x84, 0xA0]))
        assert units == {"spend:0": ExecutionUnits(1700, 476468), "mint:1": ExecutionUnits(20, 30)}
        assert json.loads(nexus.first("evaluate").content)["cbor"] == "84a0"

    @pytest.mark.parametrize(
        ("tag", "key"),
        [("CERT", "certificate"), ("REWARD", "withdrawal"), ("VOTING", "voting"), ("PROPOSING", "proposing")],
    )
    def test_evaluation_tag_names(self, tag, key):
        chain, _ = make({"evaluate": [{"redeemerTag": tag, "index": 2, "exUnits": {"mem": 1, "steps": 2}}]})
        assert chain.evaluate_tx_cbor("84a0") == {f"{key}:2": ExecutionUnits(1, 2)}

    def test_evaluation_failure_raises(self):
        chain, _ = make({"evaluate": httpx2.Response(400, json={"error": "script failed"})})
        with pytest.raises(TransactionFailedException):
            chain.evaluate_tx_cbor("84a0")
        odd, _ = make({"evaluate": [{"redeemerTag": "GUARD", "index": 0, "exUnits": {"mem": 1, "steps": 2}}]})
        with pytest.raises(TransactionFailedException, match="not a redeemer purpose"):
            odd.evaluate_tx_cbor("84a0")


# -- Stake -------------------------------------------------------------------


class TestStake:
    def test_stake_address_info(self, context):
        chain, nexus = context
        [info] = chain.stake_address_info(STAKE)
        assert info.active is True
        assert info.active_epoch == 329
        assert info.address == STAKE
        assert info.reward_account_balance == 1_234_567
        assert info.delegation_deposit == 2_000_000
        assert info.stake_delegation == POOL
        assert info.delegate_representative is None
        assert f"/api/account/{STAKE}/info" in str(nexus.first("account").url)

    def test_stake_address_info_failure_raises(self):
        chain, _ = make({"account": httpx2.Response(404, json={"error": "not found"})})
        with pytest.raises(NexusError):
            chain.stake_address_info(STAKE)

    def test_stake_pools_leave_out_retired_ones(self, context):
        chain, _ = context
        pools = chain.stake_pools()
        assert [pool.encode() for pool in pools] == [POOL]

    def test_stake_pool_info(self, context):
        chain, _ = context
        info = chain.stake_pool_info(POOL)
        params = info.pool_params
        assert params is not None
        assert params.cost == 340_000_000
        assert params.pledge == 29_950_000_000
        assert params.margin == Fraction(3, 4)
        assert params.operator.payload.hex() == POOL_DETAIL["poolIdHex"]
        assert params.vrf_keyhash.payload.hex() == POOL_DETAIL["vrfKeyHash"]
        assert params.pool_metadata is not None
        assert params.pool_metadata.url == POOL_DETAIL["metaUrl"]
        assert params.pool_metadata.pool_metadata_hash.payload.hex() == META_HASH
        assert params.relays is not None
        assert isinstance(params.relays[0], SingleHostName)
        assert isinstance(params.relays[1], SingleHostAddr)
        assert params.pool_owners is not None
        assert len(params.pool_owners) == 1
        assert info.live_stake == 1_000_000
        assert info.active_stake == 900_000
        assert info.status == PoolStatus.REGISTERED
        assert info.retiring_epoch is None

    def test_a_pool_with_a_future_retirement_is_retiring(self):
        detail = dict(POOL_DETAIL, poolStatus="RETIREMENT", retiringEpoch=335)
        chain, _ = make({"pool": detail})
        info = chain.stake_pool_info(POOL)
        assert info.status == PoolStatus.RETIRING
        assert info.retiring_epoch == 335

    def test_a_pool_past_its_retirement_is_retired(self):
        chain, _ = make({"pool": dict(POOL_DETAIL, poolStatus="RETIREMENT", retiringEpoch=300)})
        info = chain.stake_pool_info(POOL)
        assert info.status == PoolStatus.RETIRED
        assert info.retiring_epoch is None

    def test_an_unknown_pool_status_is_none(self):
        chain, _ = make({"pool": dict(POOL_DETAIL, poolStatus="PONDERING")})
        assert chain.stake_pool_info(POOL).status is None

    def test_relay_shapes(self):
        relays = [
            {"dns": "srv.example.com", "port": None},
            {"port": 3001},
        ]
        chain, _ = make({"pool": dict(POOL_DETAIL, relays=relays)})
        params = chain.stake_pool_info(POOL).pool_params
        assert params is not None and params.relays is not None
        assert isinstance(params.relays[0], MultiHostName)
        assert isinstance(params.relays[1], SingleHostAddr)

    def test_a_script_owner_is_refused(self):
        script_owner = Address(staking_part=ScriptHash(bytes(28)), network=PyCardanoNetwork.TESTNET).encode()
        chain, _ = make({"pool": dict(POOL_DETAIL, owners=[script_owner])})
        with pytest.raises(NexusError, match="not a key stake address"):
            chain.stake_pool_info(POOL)

    def test_strict_metadata_is_verified(self, context):
        chain, _ = context

        class Body:
            content = b"metadata"

            def raise_for_status(self):
                return None

        with patch("pccontext.backend.nexus.requests.get", return_value=Body()):
            with pytest.raises(PoolMetadataError, match="mismatch"):
                chain.stake_pool_info(POOL, strict=True)

        import hashlib

        matching = dict(POOL_DETAIL, metaHash=hashlib.blake2b(b"metadata", digest_size=32).hexdigest())
        good, _ = make({"pool": matching})
        with patch("pccontext.backend.nexus.requests.get", return_value=Body()):
            assert good.stake_pool_info(POOL, strict=True).pool_params is not None

    def test_strict_without_metadata_raises(self):
        detail = {k: v for k, v in POOL_DETAIL.items() if k not in ("metaUrl", "metaHash")}
        chain, _ = make({"pool": detail})
        params = chain.stake_pool_info(POOL).pool_params
        assert params is not None
        assert params.pool_metadata is None
        with pytest.raises(PoolMetadataError):
            chain.stake_pool_info(POOL, strict=True)

    def test_unreachable_metadata_is_tolerated_unless_strict(self, context):
        chain, _ = context
        import requests

        with patch("pccontext.backend.nexus.requests.get", side_effect=requests.ConnectionError("down")):
            with pytest.raises(PoolMetadataError, match="down"):
                chain.stake_pool_info(POOL, strict=True)
            assert chain.stake_pool_info(POOL).pool_params is not None


# -- Governance ---------------------------------------------------------------


class TestGovernance:
    def test_drep_info(self, context):
        chain, _ = context
        drep = DRep.decode(DREP)
        info = chain.drep_info(drep)
        assert info.drep == drep
        assert info.active is True
        assert info.stake == 400_697_542_339_535
        assert info.deposit == 500_000_000
        assert info.expiry == 340
        assert info.anchor is not None
        assert info.anchor.url == DREP_INFO["metaUrl"]
        assert info.status == DRepStatus.REGISTERED

    def test_an_unknown_drep_is_not_registered(self):
        chain, _ = make({"drep": httpx2.Response(404)})
        info = chain.drep_info(DRep.decode(DREP))
        assert info.status == DRepStatus.NOT_REGISTERED
        assert info.stake == 0

    def test_a_retired_drep(self):
        chain, _ = make({"drep": dict(DREP_INFO, status="RETIRED", active=None)})
        info = chain.drep_info(DRep.decode(DREP))
        assert info.status == DRepStatus.RETIRED
        assert info.active is False

    def test_a_half_anchor_raises(self):
        chain, _ = make({"drep": dict(DREP_INFO, metaHash=None)})
        with pytest.raises(NexusError, match="not both"):
            chain.drep_info(DRep.decode(DREP))

    def test_drep_failure_raises(self):
        chain, _ = make({"drep": httpx2.Response(500)})
        with pytest.raises(NexusError, match="HTTP 500"):
            chain.drep_info(DRep.decode(DREP))

    def test_gov_action_info_is_read_from_its_transaction(self, context):
        chain, nexus = context
        info = chain.gov_action_info(info_action())
        assert isinstance(info.gov_action, InfoAction)
        assert info.gov_action_id == info_action()
        assert info.proposed_in == 328
        assert info.expires_after == 335
        assert info.status is None
        assert f"{TX_HASH}%230" in nexus.first("proposal").url.raw_path.decode()

    @pytest.mark.parametrize("status", ["RATIFIED", "ENACTED", "DROPPED", "EXPIRED"])
    def test_a_concluded_action_reports_its_status_without_an_epoch(self, status):
        chain, _ = make({"proposal": proposal(status)})
        info = chain.gov_action_info(info_action())
        assert info.enacted_epoch is None
        assert info.reported_status == GovActionStatus(status.lower())
        assert info.status == GovActionStatus(status.lower())
        votes = chain.gov_action_votes(info_action())
        assert votes.status == GovActionStatus(status.lower())
        assert votes.as_gov_action_info().reported_status == GovActionStatus(status.lower())

    def test_a_live_action_has_no_status(self):
        chain, _ = make({"proposal": proposal("LIVE")})
        assert chain.gov_action_info(info_action()).status is None

    def test_an_action_the_transaction_does_not_make_raises(self, context):
        chain, _ = context
        second = GovActionId(transaction_id=TransactionId(bytes.fromhex(TX_HASH)), gov_action_index=1)
        with pytest.raises(NexusError, match="none at index 1"):
            chain.gov_action_info(second)

    def test_an_action_nexus_does_not_know_raises(self):
        chain, _ = make({"proposal": httpx2.Response(404)})
        with pytest.raises(NexusError, match="not found"):
            chain.gov_action_info(info_action())

    def test_an_unknown_status_raises(self):
        chain, _ = make({"proposal": proposal("PONDERING")})
        with pytest.raises(NexusError, match="PONDERING"):
            chain.gov_action_info(info_action())

    def test_a_transaction_with_another_hash_raises(self):
        chain, _ = make({"transaction_cbor": {"cbor": "84a0a0f5f6"}})
        with pytest.raises(NexusError):
            chain.gov_action_info(info_action())

    def test_votes_one_per_voter_the_latest_in_the_order_first_cast(self, context):
        chain, _ = context
        votes = chain.gov_action_votes(info_action())
        assert votes.deposit == 1_000_000_000
        assert votes.deposit_return_addr is not None
        assert votes.deposit_return_addr.startswith("stake_test1")
        assert votes.anchor is not None
        assert "hamster-stake-pool.de" in votes.anchor.url
        assert isinstance(votes.gov_action, InfoAction)
        assert votes.proposed_in == 328
        assert votes.expires_after == 335

        assert [v.vote for v in votes.drep_votes] == [Vote.NO]
        assert votes.drep_votes[0].voter is not None
        assert votes.drep_votes[0].voter.credential.payload.hex() == DREP_HASH

        assert [v.vote for v in votes.committee_votes] == [Vote.YES]
        hot = votes.committee_votes[0].voter
        assert hot is not None
        assert isinstance(hot.credential, ScriptHash)
        assert hot.credential.payload.hex() == CC_HOT

        assert [v.vote for v in votes.stake_pool_votes] == [Vote.ABSTAIN]
        assert votes.stake_pool_votes[0].voter == POOL

    def test_an_unknown_vote_or_role_raises(self):
        bad_vote = {"items": [dict(VOTES["items"][0], vote="Maybe")]}
        chain, _ = make({"votes": bad_vote})
        with pytest.raises(NexusError, match="unknown vote"):
            chain.gov_action_votes(info_action())
        bad_role = {"items": [dict(VOTES["items"][0], voterRole="Oracle")]}
        chain, _ = make({"votes": bad_role})
        with pytest.raises(NexusError, match="unknown voter role"):
            chain.gov_action_votes(info_action())

    def test_every_action_reads_each_transaction_once(self):
        second = dict(PROPOSALS["items"][0], slot=1)
        chain, nexus = make({"proposals": {"items": [PROPOSALS["items"][0], second]}})
        actions = chain.gov_actions_all()
        assert len(actions) == 2
        assert all(action.expires_after == 335 for action in actions)
        assert nexus.count("transaction_cbor") == 1
        assert nexus.count("votes") == 2


# -- Constitutional committee --------------------------------------------------


class TestCommittee:
    def test_committee_state(self, context):
        chain, _ = context
        state = chain.committee_state()
        assert len(state.members) == 3
        assert state.threshold == pytest.approx(2 / 3)
        assert all(member.hot_credential is None for member in state.members)
        assert [member.expiration for member in state.members] == [372, 372, 320]
        assert [member.status for member in state.members] == [
            CommitteeMemberStatus.ACTIVE,
            CommitteeMemberStatus.ACTIVE,
            CommitteeMemberStatus.EXPIRED,
        ]
        assert isinstance(state.members[2].cold_credential.credential, VerificationKeyHash)
        assert isinstance(state.members[0].cold_credential.credential, ScriptHash)

    def test_a_half_threshold_raises(self):
        chain, _ = make({"committee": dict(COMMITTEE, thresholdDenominator=None)})
        with pytest.raises(NexusError, match="half a fraction"):
            chain.committee_state()

    def test_a_committee_without_a_threshold(self):
        committee = {k: v for k, v in COMMITTEE.items() if not k.startswith("threshold")}
        chain, _ = make({"committee": committee})
        assert chain.committee_state().threshold is None

    def test_an_unknown_credential_type_raises(self):
        committee = dict(COMMITTEE, members=[dict(COMMITTEE["members"][0], credType="MYSTERY")])
        chain, _ = make({"committee": committee})
        with pytest.raises(NexusError, match="unknown credential type"):
            chain.committee_state()

    def test_members_by_cold_credential_and_by_current_hot_key_only(self, context):
        chain, _ = context
        payload = bytes.fromhex("84aebcfd3e00d0f87af918fc4b5e00135f407e379893df7e7d392c6a")
        cold = CommitteeColdCredential(ScriptHash(payload))
        assert chain.committee_member_info(cold=cold).expiration == 372

        as_key = CommitteeColdCredential(VerificationKeyHash(payload))
        with pytest.raises(ValueError, match="No committee member"):
            chain.committee_member_info(cold=as_key)

        current = CommitteeHotCredential(
            ScriptHash(bytes.fromhex("2ea7a78eb914d988b9d368ed88906f3bc9fc5421667dea6a366710ec"))
        )
        member = chain.committee_member_info(hot=current)
        assert member.cold_credential == cold
        assert member.hot_credential == current
        assert member.status == CommitteeMemberStatus.ACTIVE

        replaced = CommitteeHotCredential(
            ScriptHash(bytes.fromhex("4a8227024748d7ff9d52cb0ed38b715b8c41833ddfd13c0ddca93d76"))
        )
        with pytest.raises(ValueError, match="No committee member"):
            chain.committee_member_info(hot=replaced)

    def test_a_credential_is_required(self, context):
        chain, _ = context
        with pytest.raises(ValueError, match="must be provided"):
            chain.committee_member_info()


# -- Stake distributions -------------------------------------------------------


class TestDistributions:
    def test_stake_distributions_leave_out_retired_dreps_and_pools_without_stake(self):
        pools = [
            {"poolIdBech32": POOL, "poolStatus": "UPDATE", "activeStake": 900000},
            {
                "poolIdBech32": "pool1pu5jlj4q9w9jlxeu370a3c9myx47md5j5m2str0naunn2q3lkdy",
                "poolStatus": "RETIRED",
                "activeStake": None,
            },
        ]
        chain, nexus = make({"pools": pools})
        dreps = chain.drep_stake_distribution()
        assert [entry.stake for entry in dreps] == [400_697_542_339_535, 60_605_456_997_549]
        assert dreps[0].drep == DRep.decode(DREP)
        spos = chain.spo_stake_distribution()
        assert [(entry.pool_id, entry.stake) for entry in spos] == [(POOL, 900_000)]
        assert nexus.first("dreps").url.params["pageSize"] == "100"


# -- Unsupported ---------------------------------------------------------------


class TestUnsupported:
    @pytest.mark.parametrize(
        "call",
        [
            lambda chain: chain.treasury(),
            lambda chain: chain.kes_period_info(),
        ],
    )
    def test_routes_nexus_does_not_serve_raise_not_implemented(self, context, call: Callable):
        chain, _ = context
        with pytest.raises(NotImplementedError):
            call(chain)


class TestEmptyErrorBodies:
    def test_an_empty_error_body_reports_its_status(self):
        chain, _ = make({"epoch": httpx2.Response(503)})
        with pytest.raises(NexusError, match="HTTP 503"):
            _ = chain.epoch

    def test_a_200_body_that_cannot_be_parsed_raises(self):
        chain, _ = make({"epoch": httpx2.Response(200, text="<html>")})
        with pytest.raises(NexusError, match="cannot be parsed"):
            _ = chain.epoch
