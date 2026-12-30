from __future__ import annotations

from datetime import timedelta
from fractions import Fraction
from math import ceil
from typing import TYPE_CHECKING, Optional, Union

from pycardano import DRep, DRepKind, ScriptHash, VerificationKeyHash

from pccontext.exceptions import TransactionError

if TYPE_CHECKING:
    from pccontext import ChainContext

#: How long a generated transaction stays valid unless the caller says otherwise.
DEFAULT_TTL = timedelta(hours=1)


def resolve_ttl(
    context: ChainContext,
    ttl: Optional[Union[timedelta, int]] = DEFAULT_TTL,
) -> Optional[int]:
    """
    Turns a time to live into the absolute slot a transaction expires at.
    :param context: The chain context.
    :param ttl: Time from the latest block as a timedelta, an absolute slot as an int, or None for no expiry.
    :return: The absolute slot, or None.
    """
    if ttl is None:
        return None

    if isinstance(ttl, timedelta):
        if ttl <= timedelta(0):
            raise TransactionError(f"The TTL must be longer than zero, got {ttl}.")
        # Some providers report the slot length as a string, and devnets use fractions of a second.
        slot_length = Fraction(str(context.genesis_param.slot_length or 1))
        slots = ceil(Fraction(ttl // timedelta(microseconds=1), 1_000_000) / slot_length)
        return context.last_block_slot + slots

    last_slot = context.last_block_slot
    if ttl <= last_slot:
        raise TransactionError(
            f"The TTL slot {ttl} has already passed, the latest block is at slot {last_slot}. "
            "An int is an absolute slot; pass a timedelta for a duration."
        )
    return ttl


def get_drep(
    drep_kind: Optional[DRepKind] = None,
    drep_id: Optional[str] = None,
) -> DRep:
    """
    Returns a DRep object based on the provided DRep kind and ID.
    :param drep_kind: The DRep kind.
    :param drep_id: The Delegate Representative ID (hex).
    :return: A DRep object.
    """
    if drep_id is not None and drep_id.startswith("drep"):
        return DRep.decode(drep_id)
    if drep_kind in [DRepKind.ALWAYS_ABSTAIN, DRepKind.ALWAYS_NO_CONFIDENCE]:
        drep = DRep(drep_kind)
    elif drep_kind == DRepKind.SCRIPT_HASH and drep_id is not None:
        drep = DRep(drep_kind, ScriptHash(bytes.fromhex(drep_id)))
    elif drep_kind == DRepKind.VERIFICATION_KEY_HASH and drep_id is not None:
        drep_bytes = bytes.fromhex(drep_id)
        if len(drep_bytes) == 29:
            drep_bytes = drep_bytes[1:]
        drep = DRep(drep_kind, VerificationKeyHash(drep_bytes))
    else:
        raise ValueError("DRep ID must be provided for DRepKind SCRIPT_HASH or VERIFICATION_KEY_HASH.")
    return drep
