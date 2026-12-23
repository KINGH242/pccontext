"""IagonInsightChainContext against a stand-in Iagon Insight server (httpx2.MockTransport)."""

import hashlib
import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import cbor2
import httpx2
import pytest
import requests
from iagon_insight_client import AuthenticatedClient
from pycardano import (
    Address,
    DRep,
    ExecutionUnits,
    GovActionId,
    InfoAction,
    MultiHostName,
    NativeScript,
    PlutusV1Script,
    PlutusV2Script,
    PlutusV3Script,
    PoolKeyHash,
    RawCBOR,
    ScriptHash,
    ScriptPubkey,
    SingleHostAddr,
    SingleHostName,
    Transaction,
    TransactionBody,
    TransactionFailedException,
    TransactionId,
    TransactionInput,
    TransactionOutput,
    TransactionWitnessSet,
    VerificationKeyHash,
    script_hash,
)
from pycardano import Network as PyCardanoNetwork

from pccontext.backend.iagon_insight import IagonInsightChainContext
from pccontext.enums import DRepStatus, Era, Network, PoolStatus
from pccontext.exceptions import IagonInsightError, PoolMetadataError, UnsupportedNetworkError

DATA = Path(__file__).parent / "data" / "iagon"

ADDRESS = "addr1wxth3mxy0vsh8a5eyjn36e7a9x8vw02rcjeutmqc4yyll2qj38q0l"
TX_HASH = "f22467c14dc92a2f1ae32addacfab26510a5409821074d1be4cdfb92bc9ec774"
POLICY = "a0028f350aaabe0545fdcb56b039bfb08e4bb4d8c4d7c3c7d481c235"
STAKE = "stake1uxxhtq4hegdxjk3a88s4hzmnkhqry9shl3r2pum5tdgyr7qgktlxu"
DREP = "drep1000002hneyj7jl9y95m0zxdsg6dp9n9y59lvlm7xjqp4qh2jx7h"
POOL_ID = "pool1z5uqdk7dzdxaae5633fqfcu2eqzy3a3rgtuvy087fdld7yws0xt"
POOL_ID_HEX = "153806dbcd134ddee69a8c5204e38ac80448f62342f8c23cfe4b7edf"
REWARD = "stake1uy89kzrdlpaz5rzu8x95r4qnlpqhd3f8mf09edjp73vcs3qhktrtm"
VRF = "0220a5d08adbfe9554b52d7b2993be5892ac3ff340e674a377dea3e22ad1778b"

GOV_TX = json.loads((DATA / "transaction-cbor.json").read_text())

NATIVE = ScriptPubkey(VerificationKeyHash(bytes(28)))
NATIVE_HASH = str(script_hash(NATIVE))
PLUTUS = PlutusV2Script(bytes.fromhex("4e4d01000033222220051200120011"))
PLUTUS_HASH = str(script_hash(PLUTUS))


def ok(data: Any, pagination: Optional[Dict[str, Any]] = None, status: int = 200) -> httpx2.Response:
    body: Dict[str, Any] = {"success": True, "data": data}
    if pagination is not None:
        body["pagination"] = pagination
    return httpx2.Response(status, json=body)


def page(rows: List[Any], has_more: bool = False) -> httpx2.Response:
    return ok(rows, {"limit": 100, "offset": 0, "hasMore": has_more})


def transaction(script: Any = None) -> str:
    """CBOR hex of a transaction whose output 1 carries ``script``."""
    outs = [TransactionOutput(Address.from_primitive(ADDRESS), 2_000_000, script=s) for s in (None, script)]
    return Transaction(TransactionBody(inputs=[], outputs=outs, fee=0), TransactionWitnessSet()).to_cbor_hex()


def outputs(spent_by: Optional[str]) -> httpx2.Response:
    spent = {"tx_hash": spent_by, "slot_no": 205123600} if spent_by else None
    return page(
        [
            {
                "tx_hash": TX_HASH,
                "output_index": 1,
                "address": ADDRESS,
                "value": {"lovelace": 2000000},
                "spent_by": spent,
            }
        ]
    )


def routes() -> Dict[str, Any]:
    return {
        "/v1/genesis": ok(
            {
                "network_magic": 764824073,
                "network_id": "mainnet",
                "system_start": "2017-09-23T21:44:51Z",
                "epoch_length": 432000,
                "slot_length": 1,
                "slots_per_kes_period": 129600,
                "max_kes_evolutions": 62,
                "security_param": 2160,
                "active_slots_coefficient": 0.05,
                "update_quorum": 5,
                "max_lovelace_supply": "45000000000000000",
            }
        ),
        f"/v1/txs/{TX_HASH}/cbor": ok({"cbor": transaction()}),
        "/v1/epochs/latest": ok(
            {
                "tip": {"slot": 205123568, "epoch": 672, "epoch_slot": 182768},
                "network": {"era": "conway", "name": "mainnet", "sync_progress": 1},
            }
        ),
        "/v1/epochs/latest/parameters": httpx2.Response(200, text=(DATA / "parameters.json").read_text()),
        "/v1/blocks/latest": ok(
            {
                "hash": "509af022222804258ca687c80690272362e4fcb0d2c111d1163d468ff97befb9",
                "block_no": 14300154,
                "slot_no": 205123568,
                "epoch_no": 672,
                "epoch_slot": 182768,
            }
        ),
        "/v1/network": ok({"supply": {"treasury": "1700000000000000"}}),
        f"/v1/utxos/address/{ADDRESS}": page(
            [
                {
                    "transaction_id": TX_HASH,
                    "output_index": 1,
                    "address": ADDRESS,
                    "value": {"lovelace": 130779482083, "assets": {f"{POLICY}.484f534b59": 18446744073709551615}},
                    "datum_hash": "923918e403bf43c34b4ef6b48eb2ee04babed17320d8d1b9ff9ad086e86f44ec",
                    "datum_type": "inline",
                    "inline_datum": "d87980",
                    "script_hash": None,
                }
            ]
        ),
        f"/v1/txs/{TX_HASH}/utxos": ok(
            {
                "hash": TX_HASH,
                "outputs": [
                    {
                        "output_index": 1,
                        "address": ADDRESS,
                        "value": {"lovelace": 2000000},
                        "datum_hash": None,
                        "datum_type": None,
                    }
                ],
            }
        ),
        f"/v1/tx/{TX_HASH}": ok({"hash": TX_HASH, "slot_no": 205123390}),
        f"/v1/outputs/address/{ADDRESS}": outputs(None),
        f"/v1/accounts/{STAKE}": ok(
            {
                "stake_address": STAKE,
                "active": True,
                "active_epoch": 670,
                "available_rewards": "1234567",
                "pool_id": "pool1pu5jlj4q9w9jlxeu370a3c9myx47md5j5m2str0naunn2q3lkdy",
                "drep_id": None,
            }
        ),
        "/v1/tx/evaluate": ok(
            [
                {"index": 0, "purpose": "spend", "memory": 1700, "cpu": 476468},
                {"index": 1, "purpose": "mint", "memory": 20, "cpu": 30},
                {"index": 0, "purpose": "withdraw", "memory": 5, "cpu": 6},
            ]
        ),
        "/v1/tx/submit": ok({"tx_hash": GOV_TX["txHash"]}),
        f"/v1/governance/dreps/{DRep.decode(DREP).encode()}": ok(
            {
                "drep_id": DREP,
                "active": True,
                "deposit": "500000000",
                "voting_power": "26520469480928",
                "active_until": 690,
                "anchor_url": "https://drep.one/drep.jsonld",
            }
        ),
        "/v1/governance/proposals": page(
            [
                {
                    "tx_hash": GOV_TX["txHash"],
                    "cert_index": 0,
                    "type": "InfoAction",
                    "deposit": "1000000000",
                    "expiration_epoch": 335,
                    "expired_epoch": 336,
                },
                {
                    "tx_hash": TX_HASH,
                    "cert_index": 1,
                    "type": "InfoAction",
                    "deposit": "100000000000",
                    "expiration_epoch": 680,
                    "enacted_epoch": 671,
                },
            ]
        ),
        f"/v1/txs/{GOV_TX['txHash']}/cbor": ok({"cbor": GOV_TX["cbor"]}),
        "/v1/pools": page([{"pool_id": POOL_ID}]),
        f"/v1/pools/{POOL_ID}": ok(
            {
                "pool_id": POOL_ID,
                "vrf_key_hash": VRF,
                "pledge": "484000000000",
                "fixed_cost": "170000000",
                "margin": 0.02,
                "reward_account": REWARD,
                "owners": [REWARD],
                "relays": [
                    {"dns": "relay.example.com", "port": 3001, "ipv4": None, "ipv6": None, "dns_srv": None},
                    {"dns": None, "port": 3001, "ipv4": "1.2.3.4", "ipv6": None, "dns_srv": None},
                    {"dns": None, "port": 0, "ipv4": None, "ipv6": None, "dns_srv": "_srv.example.com"},
                ],
                "metadata_url": "https://example.com/pool.json",
                "metadata_hash": hashlib.blake2b(b"{}", digest_size=32).hexdigest(),
                "active_stake": "1000",
                "live_stake": "2000",
                "status": "retiring",
                "retiring_epoch": 700,
            }
        ),
        f"/v1/scripts/{NATIVE_HASH}": ok({"type": "timelock"}),
        f"/v1/scripts/{NATIVE_HASH}/json": ok(NATIVE.to_dict()),
        f"/v1/scripts/{PLUTUS_HASH}": ok({"type": "plutusV2"}),
        f"/v1/scripts/{PLUTUS_HASH}/cbor": ok({"cbor": bytes(PLUTUS).hex()}),
    }


class FakeIagon:
    """Answers each request from ``routes``, by path, and records it."""

    def __init__(self, overrides: Optional[Dict[str, Any]] = None) -> None:
        self.routes = {**routes(), **(overrides or {})}
        self.requests: List[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.routes.get(request.url.path)
        if callable(response):
            response = response(request)
        if response is None:
            return httpx2.Response(404, json={"success": False, "error": "not found"})
        return response

    def first(self, path: str) -> httpx2.Request:
        return next(r for r in self.requests if r.url.path == path)


def make(overrides: Optional[Dict[str, Any]] = None, network: Network = Network.MAINNET):
    fake = FakeIagon(overrides)
    client = AuthenticatedClient(
        base_url=IagonInsightChainContext.base_url(network),
        token="iagi_fake",
        httpx_args={"transport": httpx2.MockTransport(fake)},
    )
    return IagonInsightChainContext(api_key="iagi_fake", network=network, client=client), fake


@pytest.fixture
def ctx():
    return make()[0]


# -- Construction ------------------------------------------------------------


def test_base_urls_for_all_three_networks():
    assert IagonInsightChainContext.base_url(Network.MAINNET) == "https://mainnet.insight.iagon.com"
    assert IagonInsightChainContext.base_url(Network.PREPROD) == "https://preprod.insight.iagon.com"
    assert IagonInsightChainContext.base_url(Network.PREVIEW) == "https://preview.insight.iagon.com"
    with pytest.raises(UnsupportedNetworkError):
        IagonInsightChainContext(api_key="iagi_fake", network=Network.SANCHONET)


def test_missing_key_raises_before_any_request(monkeypatch):
    monkeypatch.delenv("PCCONTEXT_TEST_UNSET", raising=False)
    with pytest.raises(ValueError, match="API key"):
        IagonInsightChainContext(network=Network.MAINNET, environment_variable="PCCONTEXT_TEST_UNSET")
    with pytest.raises(ValueError, match="an environment variable"):
        IagonInsightChainContext(network=Network.MAINNET, environment_variable=None)


def test_key_from_environment_builds_a_bearer_client(monkeypatch):
    monkeypatch.setenv("IAGON_API_KEY", "iagi_env")
    context = IagonInsightChainContext(network=Network.PREPROD)
    assert context.client.token == "iagi_env"
    assert context.client._base_url == "https://preprod.insight.iagon.com"


def test_name_and_network():
    mainnet, _ = make()
    preprod, _ = make(network=Network.PREPROD)
    assert mainnet.name == "Iagon Insight"
    assert mainnet.network == PyCardanoNetwork.MAINNET
    assert preprod.network == PyCardanoNetwork.TESTNET


def test_requests_carry_the_bearer_key():
    context, fake = make()
    _ = context.epoch
    assert fake.requests[0].headers["Authorization"] == "Bearer iagi_fake"


# -- Chain state -------------------------------------------------------------


def test_genesis_epoch_and_tip():
    context, fake = make()
    genesis = context.genesis_param
    assert genesis.network_magic == 764_824_073
    assert genesis.epoch_length == 432_000
    assert genesis.active_slots_coefficient == Fraction(1, 20)
    assert genesis.max_lovelace_supply == 45_000_000_000_000_000
    _ = context.genesis_param
    assert sum(r.url.path == "/v1/genesis" for r in fake.requests) == 1
    assert context.epoch == 672
    assert context.last_block_slot == 205_123_568
    tip = context.chain_tip
    assert tip.block == 14_300_154
    assert tip.epoch == 672
    assert tip.hash == "509af022222804258ca687c80690272362e4fcb0d2c111d1163d468ff97befb9"


def test_last_block_slot_without_a_slot_raises():
    context, _ = make({"/v1/blocks/latest": ok({"hash": "ab", "block_no": 1})})
    with pytest.raises(ValueError, match="no slot"):
        _ = context.last_block_slot


def test_protocol_parameters_are_exact_with_ledger_ordered_cost_models():
    context, fake = make()
    p = context.protocol_param
    assert p.price_mem == Fraction(577, 10_000)
    assert p.price_step == Fraction(721, 10_000_000)
    assert p.collateral_percent == 150
    assert p.coins_per_utxo_byte == 4310
    assert len(p.cost_models["PlutusV1"]) == 332
    assert len(p.cost_models["PlutusV2"]) == 332
    assert len(p.cost_models["PlutusV3"]) == 350
    assert fake.first("/v1/epochs/latest/parameters").url.params["costModels"] == "true"
    assert context.era == Era.CONWAY


def test_protocol_parameters_are_cached_per_epoch():
    context, fake = make()
    _ = context.protocol_param
    _ = context.protocol_param
    assert sum(r.url.path == "/v1/epochs/latest/parameters" for r in fake.requests) == 1
    context._protocol_param = (671, context._protocol_param[1])  # type: ignore[index]
    _ = context.protocol_param
    assert sum(r.url.path == "/v1/epochs/latest/parameters" for r in fake.requests) == 2


def test_parameters_without_cost_models_raise():
    context, _ = make({"/v1/epochs/latest/parameters": ok({"epoch": 672, "parameters": {"min_fee_a": 44}})})
    with pytest.raises(ValueError, match="cost models"):
        context.query_protocol_parameters()


@pytest.mark.parametrize(("major", "era"), [(2, Era.SHELLEY), (6, Era.ALONZO), (8, Era.BABBAGE), (10, Era.CONWAY)])
def test_era_follows_the_protocol_major(major, era):
    context, _ = make()
    params = MagicMock(protocol_major_version=major)
    with patch.object(IagonInsightChainContext, "protocol_param", params):
        assert context.era == era


def test_treasury(ctx):
    assert ctx.treasury() == 1_700_000_000_000_000


def test_failed_request_raises():
    context, _ = make({"/v1/network": httpx2.Response(401, json={"success": False, "error": "bad key"})})
    with pytest.raises(ValueError, match="HTTP 401"):
        context.treasury()


# -- UTxOs -------------------------------------------------------------------


def test_utxos_carry_inline_datums_and_full_range_quantities():
    context, fake = make()
    utxos = context.utxos(ADDRESS)
    assert len(utxos) == 1
    utxo = utxos[0]
    assert str(utxo.input.transaction_id) == TX_HASH
    assert utxo.input.index == 1
    assert utxo.output.amount.coin == 130_779_482_083
    assets = utxo.output.amount.multi_asset[ScriptHash(bytes.fromhex(POLICY))]
    assert list(assets.values()) == [18446744073709551615]
    assert isinstance(utxo.output.datum, RawCBOR)
    assert utxo.output.datum_hash is None
    assert fake.first(f"/v1/utxos/address/{ADDRESS}").url.params["cbor"] == "true"


def test_utxos_follow_pages_and_resolve_reference_scripts():
    first = [
        {
            "transaction_id": TX_HASH,
            "output_index": i,
            "address": ADDRESS,
            "value": {"lovelace": 1},
            "datum_type": "hash",
            "datum_hash": "923918e403bf43c34b4ef6b48eb2ee04babed17320d8d1b9ff9ad086e86f44ec",
        }
        for i in range(100)
    ]
    second = [
        {"transaction_id": TX_HASH, "output_index": 100, "value": {"lovelace": 1}, "script_hash": NATIVE_HASH},
        {"transaction_id": TX_HASH, "output_index": 101, "value": {"lovelace": 1}, "script_hash": PLUTUS_HASH},
    ]

    def answer(request: httpx2.Request) -> httpx2.Response:
        return page(first, True) if request.url.params["offset"] == "0" else page(second, False)

    context, _ = make({f"/v1/utxos/address/{ADDRESS}": answer})
    utxos = context.utxos(ADDRESS)
    assert len(utxos) == 102
    assert utxos[0].output.datum_hash is not None
    assert isinstance(utxos[100].output.script, NativeScript)
    assert utxos[101].output.script == PLUTUS


def test_paging_refuses_a_partial_list():
    full = [{"pool_id": POOL_ID}] * 100
    context, _ = make({"/v1/pools": page(full, True)})
    context.max_pages = 2
    with pytest.raises(ValueError, match="refusing to return a partial list"):
        context.stake_pools()


def test_unknown_datum_type_raises():
    row = {"transaction_id": TX_HASH, "output_index": 0, "value": {"lovelace": 1}, "datum_type": "weird"}
    context, _ = make({f"/v1/utxos/address/{ADDRESS}": page([row])})
    with pytest.raises(ValueError, match="unknown datum_type"):
        context.utxos(ADDRESS)


def test_script_with_wrong_hash_or_unknown_type_raises():
    wrong = "00" * 28
    context, _ = make(
        {
            f"/v1/scripts/{wrong}": ok({"type": "plutusV2"}),
            f"/v1/scripts/{wrong}/cbor": ok({"cbor": bytes(PLUTUS).hex()}),
        }
    )
    with pytest.raises(ValueError, match="hashes to"):
        context._script(wrong)
    context, _ = make({f"/v1/scripts/{wrong}": ok({"type": "plutusV9"})})
    with pytest.raises(ValueError, match="unknown type"):
        context._script(wrong)


def test_utxo_by_input_reads_spending_from_the_output_history():
    tx_input = TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 1)
    unspent, fake = make()
    found = unspent.utxo(tx_input)
    assert found is not None
    assert found[1] is False
    assert found[0].output.amount.coin == 2_000_000
    assert fake.first(f"/v1/outputs/address/{ADDRESS}").url.params["fromSlot"] == "205123390"

    spent, _ = make({f"/v1/outputs/address/{ADDRESS}": outputs(TX_HASH)})
    assert spent.utxo(tx_input)[1] is True  # type: ignore[index]

    assert unspent.utxo(TransactionInput(tx_input.transaction_id, 7)) is None

    missing, _ = make({f"/v1/txs/{TX_HASH}/utxos": None})
    assert missing.utxo(tx_input) is None


@pytest.mark.parametrize(
    "script",
    [NATIVE, *(cls(bytes(PLUTUS)) for cls in (PlutusV1Script, PlutusV2Script, PlutusV3Script))],
    ids=["native", "v1", "v2", "v3"],
)
def test_utxo_by_input_reads_the_reference_script_from_the_transaction(script):
    """Iagon's transaction endpoint does not mention an output's reference script."""
    context, _ = make({f"/v1/txs/{TX_HASH}/cbor": ok({"cbor": transaction(script)})})
    found = context.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 1))
    assert found is not None
    assert type(found[0].output.script) is type(script)
    assert script_hash(found[0].output.script) == script_hash(script)


def test_reference_script_lookup_handles_every_output_form():
    legacy = [bytes(29), 1]
    collateral_return = {0: bytes(29), 1: 1, 3: cbor2.CBORTag(24, cbor2.dumps([2, bytes(PLUTUS)]))}
    unknown = {**collateral_return, 3: cbor2.CBORTag(24, cbor2.dumps([9, b""]))}
    body = {0: [], 1: [legacy, unknown], 2: 0, 16: collateral_return}
    context, _ = make({f"/v1/txs/{TX_HASH}/cbor": ok({"cbor": cbor2.dumps([body, {}, False, None]).hex()})})
    assert context._script_in_transaction(TX_HASH, 0) is None
    assert context._script_in_transaction(TX_HASH, 2) == PLUTUS
    with pytest.raises(IagonInsightError, match="unknown language 9"):
        context._script_in_transaction(TX_HASH, 1)


def test_utxo_by_input_follows_the_cursor_and_rejects_a_missing_output():
    calls: List[str] = []

    def history(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.params["fromSlot"])
        if len(calls) == 1:
            return ok([], {"hasMore": True, "nextCursor": "205123500"})
        return ok([], {"hasMore": False})

    context, _ = make({f"/v1/outputs/address/{ADDRESS}": history})
    with pytest.raises(ValueError, match="not in the output history"):
        context.utxo(TransactionInput(TransactionId(bytes.fromhex(TX_HASH)), 1))
    assert calls == ["205123390", "205123500"]


# -- Transactions ------------------------------------------------------------


def test_evaluation_keys_each_redeemer_by_tag_and_index():
    context, fake = make()
    units = context.evaluate_tx_cbor(bytes([0x84, 0xA0]))
    assert units["spend:0"] == ExecutionUnits(1700, 476_468)
    assert units["mint:1"] == ExecutionUnits(20, 30)
    assert units["withdrawal:0"] == ExecutionUnits(5, 6)
    assert json.loads(fake.first("/v1/tx/evaluate").content) == {"tx": "84a0"}


def test_evaluation_errors():
    context, _ = make({"/v1/tx/evaluate": httpx2.Response(400, json={"success": False, "error": "bad"})})
    with pytest.raises(TransactionFailedException):
        context.evaluate_tx_cbor("84a0")
    context, _ = make({"/v1/tx/evaluate": ok([{"index": 0, "purpose": "nope", "memory": 1, "cpu": 1}])})
    with pytest.raises(TransactionFailedException, match="not a redeemer purpose"):
        context.evaluate_tx_cbor("84a0")


def test_submit_returns_the_checked_hash():
    context, fake = make()
    assert context.submit_tx_cbor(GOV_TX["cbor"]) == GOV_TX["txHash"]
    assert json.loads(fake.first("/v1/tx/submit").content) == {"tx": GOV_TX["cbor"]}


def test_submit_errors():
    context, _ = make({"/v1/tx/submit": ok({"tx_hash": TX_HASH})})
    with pytest.raises(TransactionFailedException, match="reported transaction"):
        context.submit_tx_cbor(bytes.fromhex(GOV_TX["cbor"]))
    context, _ = make({"/v1/tx/submit": httpx2.Response(400, json={"success": False, "error": "bad"})})
    with pytest.raises(TransactionFailedException, match="HTTP 400"):
        context.submit_tx_cbor(GOV_TX["cbor"])
    with pytest.raises(TransactionFailedException, match="not a transaction"):
        context.submit_tx_cbor("84a0")


def test_transaction_cbor(ctx):
    assert ctx.transaction_cbor(GOV_TX["txHash"]).hex() == GOV_TX["cbor"]


# -- Stake -------------------------------------------------------------------


def test_stake_address_info(ctx):
    info = ctx.stake_address_info(STAKE)
    assert len(info) == 1
    assert info[0].active is True
    assert info[0].active_epoch == 670
    assert info[0].reward_account_balance == 1_234_567
    assert info[0].stake_delegation == "pool1pu5jlj4q9w9jlxeu370a3c9myx47md5j5m2str0naunn2q3lkdy"
    assert info[0].delegate_representative is None


def test_unknown_stake_address_is_empty(ctx):
    assert ctx.stake_address_info("stake1ux4anvhk6n3p308mglu4rp0gdaz8q30ewy990mhq2dznt7sdnezzn") == []


def test_stake_pools(ctx):
    pools = ctx.stake_pools()
    assert [p.pool_key_hash for p in pools] == [PoolKeyHash(bytes.fromhex(POOL_ID_HEX))]


def test_stake_pool_info(ctx):
    info = ctx.stake_pool_info(POOL_ID)
    params = info.pool_params
    assert params is not None
    assert params.operator == PoolKeyHash(bytes.fromhex(POOL_ID_HEX))
    assert params.pledge == 484_000_000_000
    assert params.cost == 170_000_000
    assert params.margin == Fraction(1, 50)
    assert len(params.pool_owners) == 1
    assert isinstance(params.relays[0], SingleHostName)
    assert isinstance(params.relays[1], SingleHostAddr)
    assert isinstance(params.relays[2], MultiHostName)
    assert params.pool_metadata is not None
    assert info.status == PoolStatus.RETIRING
    assert info.retiring_epoch == 700
    assert info.live_stake == 2000
    assert info.active_stake == 1000


def test_stake_pool_info_strict_checks_metadata(ctx):
    response = MagicMock(content=b"{}")
    with patch("pccontext.backend.iagon_insight.requests.get", return_value=response):
        assert ctx.stake_pool_info(POOL_ID, strict=True).pool_params is not None
    response = MagicMock(content=b"tampered")
    with (
        patch("pccontext.backend.iagon_insight.requests.get", return_value=response),
        pytest.raises(PoolMetadataError, match="mismatch"),
    ):
        ctx.stake_pool_info(POOL_ID, strict=True)
    with (
        patch("pccontext.backend.iagon_insight.requests.get", side_effect=requests.ConnectionError("down")),
        pytest.raises(PoolMetadataError, match="Failed to fetch"),
    ):
        ctx.stake_pool_info(POOL_ID, strict=True)


def test_stake_pool_info_without_metadata():
    pool = json.loads(routes()[f"/v1/pools/{POOL_ID}"].content)["data"]
    for key in ("metadata_url", "metadata_hash", "retiring_epoch"):
        pool.pop(key)
    pool["status"] = "active"
    context, _ = make({f"/v1/pools/{POOL_ID}": ok(pool)})
    info = context.stake_pool_info(POOL_ID)
    assert info.pool_params is not None
    assert info.pool_params.pool_metadata is None
    assert info.status == PoolStatus.REGISTERED
    with pytest.raises(PoolMetadataError, match="no off-chain metadata"):
        context.stake_pool_info(POOL_ID, strict=True)


def test_relay_without_a_host_raises():
    with pytest.raises(ValueError, match="names no host"):
        IagonInsightChainContext._relay({"port": 1})


# -- Governance --------------------------------------------------------------


def test_drep_info_and_an_unknown_drep():
    drep = DRep.decode(DREP)
    context, _ = make()
    info = context.drep_info(drep)
    assert info.active is True
    assert info.stake == 26_520_469_480_928
    assert info.deposit == 500_000_000
    assert info.expiry == 690
    assert info.status == DRepStatus.REGISTERED

    missing, _ = make({f"/v1/governance/dreps/{drep.encode()}": None})
    assert missing.drep_info(drep).status == DRepStatus.NOT_REGISTERED

    retired, _ = make({f"/v1/governance/dreps/{drep.encode()}": ok({"drep_id": DREP, "active": False})})
    assert retired.drep_info(drep).status == DRepStatus.RETIRED


def test_gov_action_info_is_read_from_its_transaction(ctx):
    gov_action_id = GovActionId(TransactionId(bytes.fromhex(GOV_TX["txHash"])), 0)
    info = ctx.gov_action_info(gov_action_id)
    assert isinstance(info.gov_action, InfoAction)
    assert info.expires_after == 335
    assert info.expired_epoch == 336
    assert info.proposed_in is None

    with pytest.raises(ValueError, match="not found"):
        ctx.gov_action_info(GovActionId(TransactionId(bytes.fromhex(TX_HASH)), 7))


def test_gov_action_info_with_no_such_procedure():
    rows = [{"tx_hash": GOV_TX["txHash"], "cert_index": 3, "type": "InfoAction"}]
    context, _ = make({"/v1/governance/proposals": page(rows)})
    with pytest.raises(ValueError, match="no proposal procedure 3"):
        context.gov_action_info(GovActionId(TransactionId(bytes.fromhex(GOV_TX["txHash"])), 3))


@pytest.mark.parametrize(
    "query",
    [
        lambda c: c.committee_state(),
        lambda c: c.committee_member_info(),
        lambda c: c.drep_stake_distribution(),
        lambda c: c.spo_stake_distribution(),
        lambda c: c.gov_actions_all(),
        lambda c: c.gov_action_votes(GovActionId(TransactionId(bytes(32)), 0)),
        lambda c: c.kes_period_info(),
    ],
)
def test_routes_iagon_does_not_serve_raise_not_implemented(ctx, query):
    with pytest.raises(NotImplementedError):
        query(ctx)


@pytest.mark.parametrize(("status", "body"), [(404, b""), (429, b""), (502, b"<html>bad gateway</html>")])
def test_error_with_an_unparseable_body_reports_the_status(status, body):
    client = AuthenticatedClient(
        base_url="https://preprod.insight.iagon.com",
        token="k",
        httpx_args={"transport": httpx2.MockTransport(lambda _request: httpx2.Response(status, content=body))},
    )
    context = IagonInsightChainContext(api_key="k", network=Network.PREPROD, client=client)

    with pytest.raises(IagonInsightError, match=f"HTTP {status}"):
        _ = context.epoch


def test_transport_failure_is_an_iagon_error():
    def fail(request):
        raise httpx2.ConnectError("refused", request=request)

    client = AuthenticatedClient(
        base_url="https://preprod.insight.iagon.com", token="k", httpx_args={"transport": httpx2.MockTransport(fail)}
    )
    context = IagonInsightChainContext(api_key="k", network=Network.PREPROD, client=client)

    with pytest.raises(IagonInsightError, match="refused"):
        _ = context.epoch
