import os
from typing import Optional

from pccontext.backend.blockfrost import BlockFrostChainContext
from pccontext.enums import Network

__all__ = ["DemeterChainContext"]

_BASE_URLS = {
    Network.MAINNET: "https://cardano-mainnet.blockfrost-m1.dmtr.host/api/v0",
    Network.PREPROD: "https://cardano-preprod.blockfrost-m1.dmtr.host/api/v0",
    Network.PREVIEW: "https://cardano-preview.blockfrost-m1.dmtr.host/api/v0",
}


class DemeterChainContext(BlockFrostChainContext):
    """A chain context backed by `Demeter <https://demeter.run/>`_'s Blockfrost-compatible API.

    Demeter (TxPipe) serves the Blockfrost API from Dolos. Blockfrost.io
    recommends it as its replacement, so every query goes through the same code
    as :class:`BlockFrostChainContext`.

    Each Demeter key serves one network. Demeter does not serve the mempool,
    ``/metrics``, IPFS or webhooks. Its rate-limit (429) and auth (401) errors
    come back with an empty body, and each evaluate call counts as 10 requests.
    Demeter also hosts Ogmios and Kupo: use :class:`OgmiosChainContext` or
    :class:`KupoChainContext` with the Demeter URL for those.

    Args:
        api_key (str): The Demeter port key. If not given, it is read from
            ``environment_variable``.
        network (Network): ``MAINNET``, ``PREPROD`` or ``PREVIEW``. It must match
            the key's network.
        environment_variable (str): The variable the key is read from. Defaults
            to ``DEMETER_API_KEY``.

    Raises:
        ValueError: When the network is not served or no key is found.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        network: Network = Network.MAINNET,
        environment_variable: Optional[str] = "DEMETER_API_KEY",
    ):
        key = api_key or (os.environ.get(environment_variable) if environment_variable else None)
        if not key:
            raise ValueError(
                f"Demeter needs an API key: pass api_key or set {environment_variable or 'an environment variable'}."
            )
        super().__init__(project_id=key, network=network, base_url=self.base_url(network))

    @staticmethod
    def base_url(network: Network) -> str:
        """The Blockfrost-compatible base URL for ``network``.

        Args:
            network (Network): The network.

        Returns:
            str: The base URL, ending in ``/api/v0``.

        Raises:
            ValueError: When Demeter does not serve the network.
        """
        try:
            return _BASE_URLS[network]
        except KeyError:
            raise ValueError(f"Demeter serves mainnet, preprod and preview only, not {network.value}.") from None

    @property
    def name(self) -> str:
        return "Demeter"
