from unittest.mock import MagicMock, Mock, PropertyMock, patch

import pytest
from pycardano import (
    Network,
    PlutusV1Script,
    PlutusV2Script,
    PlutusV3Script,
    RawCBOR,
    ScriptAll,
    ScriptPubkey,
    VerificationKeyHash,
    script_hash,
)

from pccontext import ChainContext, KupoChainContextExtension


def test_kupo_chain_context(ogmios_chain_context):
    chain_context = KupoChainContextExtension(wrapped_backend=ogmios_chain_context)
    assert chain_context.network == Network.TESTNET


class TestKupoDelegatesExtendedQueries:
    """Kupo indexes UTxOs and datums only. Every chain, pool and governance
    query must reach the wrapped backend rather than raise on its own."""

    DELEGATED_METHODS = [
        ("stake_pools", ()),
        ("stake_pool_info", ("pool1test",)),
        ("kes_period_info", ()),
        ("treasury", ()),
        ("drep_info", (None,)),
        ("gov_action_info", (None,)),
        ("gov_action_votes", (None,)),
        ("gov_actions_all", ()),
        ("committee_member_info", ()),
        ("committee_state", ()),
        ("drep_stake_distribution", ()),
        ("spo_stake_distribution", ()),
        ("utxo", (None,)),
    ]

    @pytest.mark.parametrize("method,args", DELEGATED_METHODS)
    def test_method_delegates_to_wrapped_backend(self, method, args):
        wrapped = MagicMock(spec=ChainContext)
        context = KupoChainContextExtension(wrapped_backend=wrapped)

        result = getattr(context, method)(*args)

        called = getattr(wrapped, method)
        called.assert_called_once()
        assert result is called.return_value

    @pytest.mark.parametrize("prop", ["era", "chain_tip"])
    def test_property_delegates_to_wrapped_backend(self, prop):
        wrapped = MagicMock(spec=ChainContext)
        sentinel = object()
        setattr(type(wrapped), prop, PropertyMock(return_value=sentinel))

        context = KupoChainContextExtension(wrapped_backend=wrapped)
        assert getattr(context, prop) is sentinel

    def test_unsupported_query_surfaces_the_wrapped_backends_error(self):
        """Delegation must not mask the wrapped backend's NotImplementedError."""
        context = KupoChainContextExtension(wrapped_backend=ChainContext())
        with pytest.raises(NotImplementedError, match="treasury"):
            context.treasury()


class TestUtxos:
    """Answers in the shape Kupo 2.12 gives."""

    ADDRESS = "addr_test1wqvxuvh64q9zdqgrjt76d42eclk5wgdxtnsun4808cwg0dqxy2mj0"
    DATUM = "d8799f01ff"
    DATUM_HASH = "ab" * 32

    def _output(self, script=None, **fields):
        match = {
            "transaction_id": "cd" * 32,
            "output_index": 0,
            "value": {"coins": 5000000, "assets": {}},
            "datum_hash": None,
            "datum_type": None,
            "script_hash": None,
            "spent_at": None,
            **fields,
        }
        answers = {"matches": [match], "datums": {"datum": self.DATUM}, "scripts": script}

        def get(url):
            return Mock(json=lambda: answers[url.split("/")[3]])

        wrapped = Mock(last_block_slot=1)
        with patch("pccontext.backend.kupo.requests.get", side_effect=get):
            (utxo,) = KupoChainContextExtension(wrapped, "http://kupo:1442").utxos(self.ADDRESS)
        return utxo.output

    def test_inline_datum(self):
        output = self._output(datum_hash=self.DATUM_HASH, datum_type="inline")
        assert output.datum == RawCBOR(bytes.fromhex(self.DATUM))
        assert output.datum_hash is None

    def test_inline_datum_kupo_cannot_supply_raises(self):
        """Returning its hash would describe another output."""
        with patch.object(TestUtxos, "DATUM", self.DATUM_HASH):
            with pytest.raises(ValueError, match="inline datum of cd"):
                self._output(datum_hash=self.DATUM_HASH, datum_type="inline")

    def test_hashed_datum_stays_a_hash_even_when_kupo_knows_the_datum(self):
        output = self._output(datum_hash=self.DATUM_HASH, datum_type="hash")
        assert output.datum is None
        assert output.datum_hash.payload.hex() == self.DATUM_HASH

    @pytest.mark.parametrize(
        "language,script",
        [
            ("native", ScriptAll([ScriptPubkey(VerificationKeyHash(bytes(28)))])),
            ("plutus:v1", PlutusV1Script(bytes.fromhex("450101002499"))),
            ("plutus:v2", PlutusV2Script(bytes.fromhex("450101002499"))),
            ("plutus:v3", PlutusV3Script(bytes.fromhex("450101002499"))),
        ],
    )
    def test_reference_scripts(self, language, script):
        body = script.to_cbor_hex() if language == "native" else script.hex()
        output = self._output({"language": language, "script": body}, script_hash=str(script_hash(script)))
        assert output.script == script

    def test_unknown_script_language_raises(self):
        with pytest.raises(ValueError, match="plutus:v9"):
            self._output({"language": "plutus:v9", "script": "00"}, script_hash="00" * 28)
