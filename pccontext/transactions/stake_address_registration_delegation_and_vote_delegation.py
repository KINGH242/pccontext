from datetime import timedelta
from typing import List, Optional, Union

from pycardano import (
    Address,
    DRepKind,
    ExtendedSigningKey,
    PoolOperator,
    SigningKey,
    StakeCredential,
    StakeRegistrationAndDelegationAndVoteDelegation,
    StakeVerificationKey,
    Transaction,
    TransactionBuilder,
)

from pccontext import ChainContext
from pccontext.exceptions import TransactionError
from pccontext.utils.transaction_utils import DEFAULT_TTL, get_drep, resolve_ttl


def stake_address_registration_delegation_and_vote_delegation(
    context: ChainContext,
    stake_vkey: StakeVerificationKey,
    pool_id: str,
    send_from_addr: Address,
    drep_kind: DRepKind,
    drep_id: Optional[str] = None,
    signing_keys: Optional[List[Union[SigningKey, ExtendedSigningKey]]] = None,
    ttl: Optional[Union[timedelta, int]] = DEFAULT_TTL,
) -> Transaction:
    """
    Generates an unwitnessed stake address registration and vote delegation transaction.
    :param context: The chain context.
    :param stake_vkey: The stake address vkey file.
    :param pool_id: The pool ID (hex or bech32) to delegate to.
    :param send_from_addr: The address to send from.
    :param drep_kind: The DRep kind.
    :param drep_id: The Delegate Representative ID (hex or bech32).
    :param signing_keys: List of signing keys to be used for signing the transaction.
    :param ttl: Time until expiry as a timedelta (default 1 hour), an absolute slot as an int, or None for no expiry.
    :return: An unsigned transaction object.
    """
    pool = PoolOperator.from_primitive(pool_id)

    stake_credential = StakeCredential(stake_vkey.hash())

    drep = get_drep(drep_kind, drep_id)

    stake_registration_delegation_and_vote_delegation_certificate = StakeRegistrationAndDelegationAndVoteDelegation(
        stake_credential=stake_credential,
        pool_keyhash=pool.pool_key_hash,
        drep=drep,
        coin=context.protocol_param.key_deposit,
    )

    stake_address = Address(staking_part=stake_vkey.hash(), network=context.network)

    stake_address_info = context.stake_address_info(str(stake_address))

    if (
        stake_address_info is not None
        and len(stake_address_info)
        and stake_address_info[0].active
        and stake_address_info[0].active_epoch is not None
    ):
        delegation_pool_id = stake_address_info[0].stake_delegation
        delegation_info = (
            f"Account is currently delegated to Pool with ID:  {delegation_pool_id}\n"
            if delegation_pool_id is not None
            else ""
        )
        raise TransactionError(
            f"Stake-Address: {str(stake_address)} is already registered on the chain!\n {delegation_info}"
        )

    builder = TransactionBuilder(context)
    builder.ttl = resolve_ttl(context, ttl)

    builder.add_input_address(send_from_addr)

    builder.certificates = [stake_registration_delegation_and_vote_delegation_certificate]

    if signing_keys:
        return builder.build_and_sign(
            signing_keys=signing_keys,
            change_address=send_from_addr,
        )

    transaction_body = builder.build(change_address=send_from_addr)

    return Transaction(transaction_body, builder.build_witness_set())
