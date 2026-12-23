"""
Exception classes
"""

__all__ = [
    "CardanoCLIError",
    "CardanoNodeError",
    "BlockfrostError",
    "IagonInsightError",
    "NexusError",
    "OgmiosError",
    "CardanoModelError",
    "OfflineTransferFileError",
    "NodeNotSyncedError",
    "NodeNotOnlineError",
    "BinaryExecutableError",
    "TransactionError",
    "UnsupportedNetworkError",
    "PoolMetadataError",
]
from typing import Optional


class CardanoCLIError(Exception):
    """
    Exception raised for errors in run cardano-cli.

    :param command: input command which caused the error
    :param message: explanation of the error
    """

    def __init__(self, command, message="Failed to run command"):
        self.command = command
        self.message = message
        super().__init__(self.message)


class CardanoNodeError(Exception):
    """
    Exception raised for errors in the Cardano Node.

    :param message: explanation of the error
    """

    def __init__(self, message="Failed cardano node operation"):
        self.message = message
        super().__init__(self.message)


class BlockfrostError(Exception):
    """
    Exception raised for errors with Blockfrost.

    :param message: explanation of the error
    """

    def __init__(self, message="Ogmios failed to run."):
        self.message = message
        super().__init__(self.message)


class IagonInsightError(ValueError):
    """
    Exception raised when an Iagon Insight query fails or returns data that cannot be used.

    A subclass of :class:`ValueError`, so code that caught ``ValueError`` keeps working.

    :param message: explanation of the error
    :param status_code: the HTTP status Iagon answered with, when the query got that far
    :param retry_after: the ``Retry-After`` header Iagon sent, if any
    """

    def __init__(
        self,
        message="Iagon Insight query failed.",
        status_code: Optional[int] = None,
        retry_after: Optional[str] = None,
    ):
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(self.message)


class NexusError(ValueError):
    """
    Exception raised when a Nexus query fails or returns data that cannot be used.

    A subclass of :class:`ValueError`, so code that caught ``ValueError`` keeps working.

    :param message: explanation of the error
    """

    def __init__(self, message="Nexus query failed."):
        self.message = message
        super().__init__(self.message)


class OgmiosError(Exception):
    """
    Exception raised for errors with Ogmios.

    :param message: explanation of the error
    """

    def __init__(self, message="Ogmios failed to run."):
        self.message = message
        super().__init__(self.message)


class CardanoModelError(Exception):
    """
    Exception raised for errors in a Cardano model class.

    :param message: explanation of the error
    """

    def __init__(self, message="Error in a Cardano model"):
        self.message = message
        super().__init__(self.message)


class OfflineTransferFileError(Exception):
    """
    Exception raised for errors in offline transfer file.

    :param message: explanation of the error
    """

    def __init__(self, message="Error working offline"):
        self.message = message
        super().__init__(self.message)


class NodeNotSyncedError(Exception):
    """
    Exception raised when the node is not synced

    :param message: explanation of the error
    """

    def __init__(self, message="Node is not fully SYNCED"):
        self.message = message
        super().__init__(self.message)


class NodeNotOnlineError(Exception):
    """
    Exception raised when the node is not online

    :param message: explanation of the error
    """

    def __init__(self, message="Node is not ONLINE"):
        self.message = message
        super().__init__(self.message)


class BinaryExecutableError(Exception):
    """
    Exception raised when a binary executable did not run successfully

    :param message: explanation of the error
    """

    def __init__(self, message="Binary executable did not run successfully"):
        self.message = message
        super().__init__(self.message)


class TransactionError(Exception):
    """
    Exception raised when a transaction did not build successfully

    :param message: explanation of the error
    """

    def __init__(self, message="Transaction did not build successfully"):
        self.message = message
        super().__init__(self.message)


class UnsupportedNetworkError(Exception):
    """
    Exception raised when a network is not supported

    :param message: explanation of the error
    """

    def __init__(self, network: str):
        self.message = f"Unsupported network: {network}"
        super().__init__(self.message)


class PoolMetadataError(Exception):
    """
    Exception raised when a stake pool's off-chain metadata cannot be fetched
    or does not match the hash registered on-chain.

    Only raised by ``stake_pool_info(..., strict=True)``; the default,
    non-strict call tolerates metadata problems so the on-chain parameters can
    still be returned.

    :param message: explanation of the error
    """

    def __init__(self, message="Pool metadata could not be verified."):
        self.message = message
        super().__init__(self.message)
