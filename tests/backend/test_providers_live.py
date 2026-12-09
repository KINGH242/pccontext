"""The hosted-API contexts against the real Demeter, Iagon Insight and Nexus APIs.

Skipped unless ``PCCONTEXT_LIVE_TESTS=1``. Each provider and network runs only
when its key is set:

* Iagon Insight: ``IAGON_API_KEY`` (one key, every network)
* Nexus: ``NEXUS_API_KEY``, ``NEXUS_API_KEY_PREPROD``, ``NEXUS_API_KEY_PREVIEW``
* Demeter: ``DEMETER_API_KEY`` or ``DEMETER_BLOCKFROST_API_KEY`` (one network per key,
  named by ``DEMETER_NETWORK``, default mainnet)

Keys come from 1Password::

    just test-live-providers

Everything here only reads.
"""

import os
from typing import Callable, Dict, List

import pytest
from pycardano import Address
from pycardano.backend.base import GenesisParameters as PyCardanoGenesisParameters
from pycardano.backend.base import ProtocolParameters as PyCardanoProtocolParameters

from pccontext import DemeterChainContext, IagonInsightChainContext, Network, NexusChainContext
from pccontext.backend.base import ChainContext

LIVE = os.environ.get("PCCONTEXT_LIVE_TESTS") == "1"

NETWORKS = [Network.MAINNET, Network.PREPROD, Network.PREVIEW]

#: Testnet wallets that hold test ada, so their UTxO lists are not empty. Mainnet's
#: address is found at run time (see :func:`funded`), or set ``PCCONTEXT_MAINNET_ADDRESS``.
FUNDED = {
    Network.PREPROD: "addr_test1qz4jqy2zxzrv0w9st6dswdeknplytqrntffsklk87uuky08xx93gprv20sax56t0hmgj5my04kl5cajtggctfx707gyq02rsyx",
    Network.PREVIEW: "addr_test1qr8frtqv805mpvnpq0pqunpk4jqgapp5rp9slj899n7tkwvvf509ychrk8j0tjsazxgpmq8ytaz63nyt7qjlp3mrcn3sk7a5tm",
}

MAGIC = {Network.MAINNET: 764824073, Network.PREPROD: 1, Network.PREVIEW: 2}

NEXUS_KEYS = {
    Network.MAINNET: "NEXUS_API_KEY",
    Network.PREPROD: "NEXUS_API_KEY_PREPROD",
    Network.PREVIEW: "NEXUS_API_KEY_PREVIEW",
}


#: Demeter keys are per network. ``DEMETER_API_KEY`` with ``DEMETER_NETWORK`` (default
#: mainnet) still works for a single key.
DEMETER_KEYS = {
    Network.MAINNET: "DEMETER_API_KEY_MAINNET",
    Network.PREPROD: "DEMETER_API_KEY_PREPROD",
    Network.PREVIEW: "DEMETER_API_KEY_PREVIEW",
}


def _demeter_key(network: Network) -> str:
    key = os.environ.get(DEMETER_KEYS[network])
    if key:
        return key
    single = os.environ.get("DEMETER_API_KEY") or os.environ.get("DEMETER_BLOCKFROST_API_KEY") or ""
    if single and Network(os.environ.get("DEMETER_NETWORK", "mainnet")) == network:
        return single
    return ""


#: provider name -> (whether it can serve ``network``, factory)
PROVIDERS: Dict[str, tuple] = {
    "iagon": (
        lambda network: bool(os.environ.get("IAGON_API_KEY")),
        lambda network: IagonInsightChainContext(network=network),
    ),
    "nexus": (
        lambda network: bool(os.environ.get(NEXUS_KEYS[network])),
        lambda network: NexusChainContext(network=network),
    ),
    "demeter": (
        lambda network: bool(_demeter_key(network)),
        lambda network: DemeterChainContext(api_key=_demeter_key(network), network=network),
    ),
}


def _cases() -> List:
    cases = []
    for name, (available, _) in PROVIDERS.items():
        for network in NETWORKS:
            cases.append(
                pytest.param(
                    name,
                    network,
                    id=f"{name}-{network.value}",
                    marks=pytest.mark.skipif(
                        not (LIVE and available(network)),
                        reason=f"set PCCONTEXT_LIVE_TESTS=1 and a {name} key for {network.value}",
                    ),
                )
            )
    return cases


_contexts: Dict[tuple, ChainContext] = {}


def context(name: str, network: Network) -> ChainContext:
    key = (name, network)
    if key not in _contexts:
        factory: Callable[[Network], ChainContext] = PROVIDERS[name][1]
        _contexts[key] = factory(network)
    return _contexts[key]


def _mainnet_address() -> str:
    """An address holding an unspent output from a block about 100 blocks back.

    Old enough for every provider to have indexed it. Found through Iagon Insight.
    """
    from iagon_insight_client import AuthenticatedClient
    from iagon_insight_client.api.insight_addresses import get_utxos_address_address
    from iagon_insight_client.api.insight_blocks import get_blocks_hash_or_number_txs, get_blocks_latest
    from iagon_insight_client.api.insight_transactions import get_txs_tx_hash_utxos

    if not os.environ.get("IAGON_API_KEY"):
        pytest.skip("set PCCONTEXT_MAINNET_ADDRESS or IAGON_API_KEY to pick a mainnet address")
    with AuthenticatedClient(
        base_url=IagonInsightChainContext.base_url(Network.MAINNET), token=os.environ["IAGON_API_KEY"]
    ) as api:
        latest = get_blocks_latest.sync(client=api).to_dict()["data"]["block_no"]
        for block_no in range(latest - 100, latest - 140, -1):
            for tx_hash in get_blocks_hash_or_number_txs.sync(str(block_no), client=api).to_dict()["data"]["txs"]:
                for output in get_txs_tx_hash_utxos.sync(tx_hash, client=api).to_dict()["data"]["outputs"]:
                    address = output["address"]
                    held = get_utxos_address_address.sync(address, client=api, limit=101).to_dict()["data"]
                    # A staked address with a few UTxOs: quick to read from every provider.
                    if address.startswith("addr1q") and 0 < len(held) <= 100:
                        return address
    raise AssertionError("no suitable mainnet address in blocks 100 to 140 back")


def funded(network: Network) -> str:
    if network not in FUNDED:
        FUNDED[network] = os.environ.get("PCCONTEXT_MAINNET_ADDRESS") or _mainnet_address()
    return FUNDED[network]


def stake_address(address: str) -> str:
    parsed = Address.from_primitive(address)
    return str(Address(staking_part=parsed.staking_part, network=parsed.network))


@pytest.mark.parametrize(("name", "network"), _cases())
class TestEveryProviderAndNetwork:
    def test_network(self, name: str, network: Network) -> None:
        assert context(name, network).network == network.get_network()

    def test_tip_and_epoch(self, name: str, network: Network) -> None:
        live = context(name, network)
        assert live.epoch > 0
        assert live.last_block_slot > 0

    def test_protocol_and_genesis_parameters(self, name: str, network: Network) -> None:
        live = context(name, network)
        params = live.protocol_param
        assert isinstance(params, PyCardanoProtocolParameters)
        assert params.min_fee_constant > 0
        assert params.max_tx_size > 0
        genesis = live.genesis_param
        assert isinstance(genesis, PyCardanoGenesisParameters)
        assert genesis.epoch_length > 0
        assert genesis.network_magic == MAGIC[network]

    def test_utxos_and_one_input(self, name: str, network: Network) -> None:
        live = context(name, network)
        utxos = live.utxos(funded(network))
        assert utxos, f"no UTxOs at {funded(network)}"
        first = utxos[0]
        found = live.utxo(first.input)
        assert found is not None
        assert found[0].output.amount == first.output.amount

    def test_stake_address_info(self, name: str, network: Network) -> None:
        live = context(name, network)
        info = live.stake_address_info(stake_address(funded(network)))
        assert isinstance(info, list)


@pytest.mark.skipif(not LIVE, reason="set PCCONTEXT_LIVE_TESTS=1")
@pytest.mark.parametrize("network", NETWORKS, ids=[n.value for n in NETWORKS])
def test_providers_agree_on_utxos(network: Network) -> None:
    """Every provider with a key for ``network`` returns the same UTxOs, byte for byte."""
    names = [name for name, (available, _) in PROVIDERS.items() if available(network)]
    if len(names) < 2:
        pytest.skip(f"fewer than two providers have a key for {network.value}")
    sets = {
        name: {str(u.input): u.output.to_cbor_hex() for u in context(name, network).utxos(funded(network))}
        for name in names
    }
    first, *rest = names
    for other in rest:
        assert sets[other] == sets[first], f"{other} and {first} disagree"
