"""Demeter, and Blockfrost-compatible endpoints reached through BlockFrostChainContext."""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from pycardano.network import Network as PyCardanoNetwork

from pccontext import BlockFrostChainContext, DemeterChainContext
from pccontext.enums import Network

EPOCH = {"epoch": 500, "end_time": 1 << 40}


@pytest.fixture
def sent():
    """Answers every HTTP request with the latest epoch and records the requests sent."""
    requests_sent: list[requests.PreparedRequest] = []

    def send(_session, request, **_kwargs):
        requests_sent.append(request)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(EPOCH).encode()
        response.headers["Content-Type"] = "application/json"
        response.url = request.url
        return response

    with patch.object(requests.Session, "send", send):
        yield requests_sent


@pytest.mark.parametrize(
    ("network", "url"),
    [
        (Network.MAINNET, "https://cardano-mainnet.blockfrost-m1.dmtr.host/api/v0/epochs/latest"),
        (Network.PREPROD, "https://cardano-preprod.blockfrost-m1.dmtr.host/api/v0/epochs/latest"),
        (Network.PREVIEW, "https://cardano-preview.blockfrost-m1.dmtr.host/api/v0/epochs/latest"),
    ],
)
def test_demeter_sends_the_key_to_the_network_host(sent, network, url):
    context = DemeterChainContext(api_key="dmtr_key", network=network)

    assert context.name == "Demeter"
    assert sent[0].url == url
    assert sent[0].headers["project_id"] == "dmtr_key"


def test_demeter_network(sent):
    assert DemeterChainContext(api_key="k", network=Network.MAINNET).network == PyCardanoNetwork.MAINNET
    assert DemeterChainContext(api_key="k", network=Network.PREVIEW).network == PyCardanoNetwork.TESTNET


def test_demeter_reads_the_key_from_the_environment(sent, monkeypatch):
    monkeypatch.setenv("DEMETER_API_KEY", "from_env")

    DemeterChainContext(network=Network.PREPROD)

    assert sent[0].headers["project_id"] == "from_env"


def test_demeter_reads_a_named_environment_variable(sent, monkeypatch):
    monkeypatch.setenv("MY_DEMETER_KEY", "named")

    DemeterChainContext(network=Network.PREPROD, environment_variable="MY_DEMETER_KEY")

    assert sent[0].headers["project_id"] == "named"


def test_demeter_needs_a_key(monkeypatch):
    monkeypatch.delenv("DEMETER_API_KEY", raising=False)

    with pytest.raises(ValueError, match="DEMETER_API_KEY"):
        DemeterChainContext(network=Network.MAINNET)


def test_demeter_refuses_other_networks():
    with pytest.raises(ValueError, match="sanchonet"):
        DemeterChainContext(api_key="k", network=Network.SANCHONET)


def test_demeter_is_a_blockfrost_context():
    assert issubclass(DemeterChainContext, BlockFrostChainContext)


def test_keyless_endpoint_sends_no_project_id(sent, monkeypatch):
    # A Blockfrost key in the environment must not leak to someone else's endpoint.
    monkeypatch.setenv("BLOCKFROST_PROJECT_ID", "mainnetSECRET")

    context = BlockFrostChainContext(network=Network.PREVIEW, base_url="http://localhost:3000/api/v0")

    assert sent[0].url == "http://localhost:3000/api/v0/epochs/latest"
    assert "project_id" not in sent[0].headers
    assert context.name == "Blockfrost"


@pytest.mark.parametrize(
    "base_url",
    [
        "https://host.example/api",
        "https://host.example/api/",
        "https://host.example/api/v0",
        "https://host.example/api/v0/",
    ],
)
def test_base_url_with_or_without_the_version(sent, base_url):
    BlockFrostChainContext("key", network=Network.PREPROD, base_url=base_url)

    assert sent[0].url == "https://host.example/api/v0/epochs/latest"


def test_custom_endpoint_with_a_key(sent):
    BlockFrostChainContext("nxs_key", network=Network.MAINNET, base_url="https://nexus.gerowallet.io/api/v0")

    assert sent[0].headers["project_id"] == "nxs_key"


def test_keyless_needs_a_network():
    with pytest.raises(ValueError, match="network"):
        BlockFrostChainContext(base_url="http://localhost:3000/api")


def test_blockfrost_io_still_needs_a_key():
    with pytest.raises(ValueError, match="Project ID must be provided"):
        BlockFrostChainContext(network=Network.MAINNET)


@patch("pccontext.backend.blockfrost.BlockFrostApi")
def test_default_blockfrost_url_is_unchanged(mock_api):
    mock_api.return_value = MagicMock()

    BlockFrostChainContext("mainnetKEY")

    assert mock_api.call_args.kwargs["base_url"] == "https://cardano-mainnet.blockfrost.io/api"
