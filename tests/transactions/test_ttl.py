import inspect
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pycardano import (
    Address,
    DRepKind,
    PaymentSigningKey,
    StakeSigningKey,
    StakeVerificationKey,
)

import pccontext.transactions as transactions
from pccontext.exceptions import TransactionError
from pccontext.models import StakeAddressInfo
from pccontext.utils.transaction_utils import resolve_ttl

TIP = 41008115
ADDRESS = Address.from_primitive(
    "addr1x8nz307k3sr60gu0e47cmajssy4fmld7u493a4xztjrll0aj764lvrxdayh2ux30fl0ktuh27csgmpevdu89jlxppvrswgxsta"
)
POOL_ID = "dd0b5f0c8db566f23b3ac2ffd63c4b5ea2afe1d2ca7c9810b1827e2f"
REGISTERS = {
    "stake_address_registration",
    "stake_address_registration_and_delegation",
    "stake_address_registration_and_vote_delegation",
    "stake_address_registration_delegation_and_vote_delegation",
}
BUILDERS = sorted(
    name
    for name, function in inspect.getmembers(transactions, inspect.isfunction)
    if "send_from_addr" in inspect.signature(function).parameters
)


def _build(name, context, **kwargs):
    """Call a builder by name with whatever it needs, on an address in the state it needs."""
    function = getattr(transactions, name)
    needed = inspect.signature(function).parameters
    arguments = {
        "stake_vkey": StakeVerificationKey.from_signing_key(StakeSigningKey.generate()),
        "send_from_addr": ADDRESS,
        "pool_id": POOL_ID,
        "drep_kind": DRepKind.ALWAYS_ABSTAIN,
    }
    info = [] if name in REGISTERS else [StakeAddressInfo(active=True, active_epoch=1, reward_account_balance=1000000)]
    with patch.object(type(context), "stake_address_info", return_value=info):
        return function(context, **{k: v for k, v in arguments.items() if k in needed}, **kwargs)


def test_every_builder_is_covered():
    assert len(BUILDERS) == 9


@pytest.mark.parametrize("signed", [False, True])
@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({}, TIP + 3600),
        ({"ttl": timedelta(minutes=10)}, TIP + 600),
        ({"ttl": TIP + 5}, TIP + 5),
        ({"ttl": None}, None),
    ],
)
@pytest.mark.parametrize("name", BUILDERS)
def test_builders_set_the_ttl(chain_context, name, kwargs, expected, signed):
    if signed:
        kwargs = {**kwargs, "signing_keys": [PaymentSigningKey.generate()]}
    body = _build(name, chain_context, **kwargs).transaction_body
    assert body.ttl == expected
    assert type(body).from_cbor(body.to_cbor()).ttl == expected


@pytest.mark.parametrize("name", BUILDERS)
def test_builders_refuse_a_slot_that_has_passed(chain_context, name):
    with pytest.raises(TransactionError, match="already passed"):
        _build(name, chain_context, ttl=3600)


def _context(slot_length, tip=1000):
    return SimpleNamespace(genesis_param=SimpleNamespace(slot_length=slot_length), last_block_slot=tip)


@pytest.mark.parametrize(
    "slot_length, slots",
    [(1, 3600), ("1", 3600), (0.2, 18000), (0.1, 36000), (20, 180), (7, 515), (None, 3600)],
)
def test_the_duration_follows_the_slot_length(slot_length, slots):
    assert resolve_ttl(_context(slot_length)) == 1000 + slots


@pytest.mark.parametrize("ttl", [timedelta(0), timedelta(seconds=-1)])
def test_a_duration_must_be_positive(ttl):
    with pytest.raises(TransactionError, match="longer than zero"):
        resolve_ttl(_context(1), ttl)


@pytest.mark.parametrize("ttl", [0, 999, 1000])
def test_a_slot_must_be_after_the_tip(ttl):
    with pytest.raises(TransactionError, match="already passed"):
        resolve_ttl(_context(1), ttl)


def test_none_does_not_query_the_chain():
    assert resolve_ttl(SimpleNamespace(), None) is None


def test_the_ttl_is_paid_for(chain_context):
    """The fee is calculated with the TTL in the body."""
    with_ttl = _build("stake_address_registration", chain_context).transaction_body
    without = _build("stake_address_registration", chain_context, ttl=None).transaction_body
    assert with_ttl.fee > without.fee
