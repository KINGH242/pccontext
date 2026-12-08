Chain contexts
==============

Every context in this library implements the same interface, so the choice
between them is about where your chain data comes from, not about what you can do
with it once you have one.

.. contents::
   :local:
   :depth: 1

Choosing a context
------------------

.. list-table::
   :header-rows: 1
   :widths: 26 40 34

   * - Context
     - Use it when
     - Runs against
   * - :ref:`Blockfrost <ctx-blockfrost>`
     - Existing code only: Blockfrost.io is shutting down. Also any
       Blockfrost-compatible endpoint, such as your own Dolos.
     - Hosted service or your own server
   * - :ref:`Demeter <ctx-demeter>`
     - You want Blockfrost's API from the provider Blockfrost recommends.
     - Hosted service
   * - :ref:`Iagon Insight <ctx-iagon-insight>`
     - You want mainnet or preprod UTxOs with datums and scripts resolved.
     - Hosted service
   * - :ref:`Nexus <ctx-nexus>`
     - You want the widest hosted governance coverage, including stake
       distributions.
     - Hosted service
   * - :ref:`Koios <ctx-koios>`
     - You want a hosted API with no signup.
     - Hosted service
   * - :ref:`Ogmios <ctx-ogmios>`
     - You run your own node and want a live WebSocket connection.
     - Your own node
   * - :ref:`Kupo <ctx-kupo>`
     - Ogmios UTxO queries are too slow; you need an index.
     - Your own node
   * - :ref:`cardano-cli <ctx-cardano-cli>`
     - You have a node socket and prefer shelling out to the CLI.
     - Your own node
   * - :ref:`Yaci DevKit <ctx-yaci-devkit>`
     - You are testing against a local devnet.
     - Local devnet
   * - :ref:`Offline transfer file <ctx-offline-transfer-file>`
     - The signing machine has no network at all.
     - A JSON file

A note on the ``network`` argument
----------------------------------

The contexts do not agree on how the network is specified, because each follows
the convention of the service behind it. This trips people up, so it is worth
stating plainly:

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - Context
     - ``network`` argument
   * - ``BlockFrostChainContext``, ``CardanoCliChainContext``
     - :class:`pccontext.Network` — ``MAINNET``, ``PREPROD``, ``PREVIEW``,
       ``SANCHONET``, ``GUILDNET``, ``CUSTOM``
   * - ``DemeterChainContext``, ``NexusChainContext``
     - :class:`pccontext.Network` — ``MAINNET`` (default), ``PREPROD`` or ``PREVIEW``
   * - ``IagonInsightChainContext``
     - :class:`pccontext.Network` — ``MAINNET`` (default) or ``PREPROD``
   * - ``OgmiosChainContext``
     - :class:`pycardano.Network` — ``MAINNET`` or ``TESTNET`` only
   * - ``KoiosChainContext``
     - a plain string, ``"mainnet"`` by default
   * - ``KupoChainContextExtension``, ``YaciDevkitChainContext``, ``OfflineTransferFileContext``
     - none — taken from the wrapped context, the devnet, or the file

The read-only ``.network`` property always returns a
:class:`pycardano.Network`, whichever context you are on, because that is what
PyCardano's transaction builder expects.

.. _ctx-blockfrost:

Blockfrost
----------

.. warning::

   Blockfrost.io is shutting down: preview closes on 2026-12-15, preprod on
   2026-12-30 and mainnet on 2027-01-31. Move to :ref:`Demeter <ctx-demeter>`,
   :ref:`Koios <ctx-koios>`, :ref:`Iagon Insight <ctx-iagon-insight>` or
   :ref:`Nexus <ctx-nexus>`.

A wrapper around the `Blockfrost <https://blockfrost.io/>`_ API.

.. code-block:: python

   from pccontext import BlockFrostChainContext, Network

   context = BlockFrostChainContext(
       project_id="your_project_id",
       network=Network.MAINNET,
   )

The project ID is scoped to one network by Blockfrost, so it must match the
``network`` you pass.

**Any Blockfrost-compatible API.** Pass ``base_url`` to use another server that
serves the Blockfrost API, such as a self-hosted
`Dolos <https://github.com/txpipe/dolos>`_. The URL may end in ``/api`` or
``/api/v0``. The ``project_id`` is optional with a ``base_url``: without one, no
``project_id`` header is sent, and a ``BLOCKFROST_PROJECT_ID`` in the
environment is never sent to that server. ``network`` is then required.

.. code-block:: python

   context = BlockFrostChainContext(
       network=Network.PREVIEW,
       base_url="http://localhost:3000/api/v0",
   )

.. _ctx-demeter:

Demeter
-------

`Demeter <https://demeter.run/>`_ (TxPipe) serves the Blockfrost API from Dolos,
and is the replacement Blockfrost recommends. ``DemeterChainContext`` is a
``BlockFrostChainContext`` pointed at Demeter, so it answers every query the
same way.

.. code-block:: python

   from pccontext import DemeterChainContext, Network

   context = DemeterChainContext(api_key="dmtr_...", network=Network.PREPROD)

Each Demeter key serves one network. Without ``api_key`` the key is read from
``DEMETER_API_KEY``, or from the variable named in ``environment_variable``.
Demeter does not serve the mempool, ``/metrics``, IPFS or webhooks. Its 401 and
429 errors come back with an empty body, and each evaluate call counts as ten
requests.

.. _ctx-iagon-insight:

Iagon Insight
-------------

Reads `Iagon Insight <https://insight.iagon.com/>`_'s own API (``/v1``) through
the `iagon-insight-python-client <https://github.com/Kingpin-Apps/iagon-insight-python-client>`_
package. Mainnet, preprod and preview. One ``iagi_`` key works on all three
networks.

.. code-block:: python

   from pccontext import IagonInsightChainContext, Network

   context = IagonInsightChainContext(api_key="iagi_...", network=Network.MAINNET)

Without ``api_key`` the key is read from ``IAGON_API_KEY``. Iagon's API has no
committee or per-proposal vote routes, no stake distributions and no pool
operational-certificate counter, so ``gov_action_votes``, ``gov_actions_all``,
``committee_state``, ``committee_member_info``, ``drep_stake_distribution``,
``spo_stake_distribution`` and ``kes_period_info`` raise
``NotImplementedError``. A failed request raises
:class:`pccontext.IagonInsightError`.

.. _ctx-nexus:

Nexus
-----

Reads GeroWallet's `Nexus <https://nexus.gerowallet.io/>`_ API through the
`gerowallet-nexus-python-client <https://github.com/Kingpin-Apps/gerowallet-nexus-python-client>`_
package. Mainnet, preprod and preview, all from one host.

.. code-block:: python

   from pccontext import NexusChainContext, Network

   context = NexusChainContext(api_key="nxs_...", network=Network.PREVIEW)

Each Nexus key serves one network. Without ``api_key`` the key is read from
``NEXUS_API_KEY`` (mainnet), ``NEXUS_API_KEY_PREPROD`` or
``NEXUS_API_KEY_PREVIEW``, or from the variable named in
``environment_variable``. A failed request raises :class:`pccontext.NexusError`.

Nexus has no treasury or KES route, so ``treasury`` and ``kes_period_info`` raise
``NotImplementedError``. Other limits:

* Governance actions are read from the transaction that proposed them. Nexus
  reports a concluded action's status without the epoch it was reached in, so
  the ``*_epoch`` fields stay ``None`` and the status is in
  ``reported_status``. Votes are the latest per voter.
* Committee members carry no hot credentials, because Nexus does not say
  whether a hot key hash is a key or a script. Resignations are not reported.
* ``drep_stake_distribution`` leaves out retired DReps and the always-abstain
  and always-no-confidence options.
* ``spo_stake_distribution`` is active stake only, and reads every pool ever
  registered (more than 6,000 on mainnet, 100 per request).

.. _ctx-koios:

Koios
-----

A wrapper around `Koios <https://api.koios.rest/>`_, a community-run public API.
The distinguishing feature is that it needs no credentials at all:

.. code-block:: python

   from pccontext import KoiosChainContext

   context = KoiosChainContext()

An API key raises your rate limit but is optional:

.. code-block:: python

   context = KoiosChainContext(
       api_key="your_api_key",
       network="mainnet",
       endpoint="https://api.koios.rest/api/v1/",
   )

For a testnet, point ``endpoint`` at that network's Koios deployment and set
``network`` to a value other than ``"mainnet"`` — any other string is treated as
a testnet when the ``.network`` property is derived.

Koios has no PyCardano equivalent.

.. _ctx-ogmios:

Ogmios
------

Talks to an `Ogmios <https://ogmios.dev/>`_ server (**v7**) in front of your own
Cardano node, through the `pyogmios <https://github.com/Kingpin-Apps/pyogmios>`_
client. Every query shares one WebSocket connection, opened on first use;
``close()`` it, or use the context in a ``with`` block, when you are done.

.. code-block:: python

   from pccontext import OgmiosChainContext

   context = OgmiosChainContext(host="localhost", port=1337)

For a secure connection and explicit network:

.. code-block:: python

   from pycardano import Network

   context = OgmiosChainContext(
       host="ogmios.example.com",
       port=443,
       secure=True,
       network=Network.MAINNET,
   )

For hosted Ogmios that needs an API key, pass a configured pyogmios client:

.. code-block:: python

   import pyogmios

   context = OgmiosChainContext(
       client=pyogmios.Client(
           "wss://ogmios.example.com", headers={"dmtr-api-key": "..."}
       ),
   )

Errors Ogmios reports are raised as pyogmios' typed exceptions, so a rejected
submission raises, for example, ``pyogmios.errors.MissingSignatoriesError``.

.. note::

   This context is v7-only. For Ogmios v6 or v5, use PyCardano's
   ``OgmiosV6ChainContext`` or ``OgmiosV5ChainContext``.

Results are cached to avoid hammering the node. ``refetch_chain_tip_interval``
controls how often the chain tip is re-read (it defaults to roughly half the
expected block time derived from genesis), while ``utxo_cache_size`` and
``datum_cache_size`` bound the UTxO and datum caches.

.. _ctx-kupo:

Kupo
----

`Kupo <https://cardanosolutions.github.io/kupo/>`_ is a fast chain indexer. It
does not provide protocol parameters or submit transactions, so this context is
an *extension*: it wraps another context and takes over only the UTxO and datum
queries.

.. code-block:: python

   from pccontext import OgmiosChainContext, KupoChainContextExtension

   context = KupoChainContextExtension(
       wrapped_backend=OgmiosChainContext(host="localhost", port=1337),
       kupo_url="http://localhost:1442",
   )

Any context can be wrapped, not just Ogmios. Everything the extension does not
handle is delegated to the wrapped context, including
``stake_address_info``.

If ``kupo_url`` is omitted, queries fall through to the wrapped backend, which
makes it safe to construct the extension unconditionally and enable Kupo by
configuration.

.. _ctx-cardano-cli:

cardano-cli
-----------

Shells out to a local ``cardano-cli`` against a node socket. This is the context
with the most direct view of the node — it is the one that reports the full
genesis and the complete protocol parameter set without an intermediary.

.. code-block:: python

   from pathlib import Path
   from pccontext import CardanoCliChainContext, Network

   context = CardanoCliChainContext(
       binary=Path("/usr/local/bin/cardano-cli"),
       socket=Path("/run/cardano/node.socket"),
       config_file=Path("/etc/cardano/config.json"),
       network=Network.MAINNET,
   )

If the node runs in Docker, pass a
:class:`~pccontext.backend.cardano_cli.DockerConfig` instead of a local socket
and the commands are executed inside the container:

.. code-block:: python

   from pccontext import CardanoCliChainContext, DockerConfig, Network

   context = CardanoCliChainContext(
       binary=Path("cardano-cli"),
       socket=Path("/ipc/node.socket"),
       config_file=Path("/config/config.json"),
       network=Network.MAINNET,
       docker_config=DockerConfig(container_name="cardano-node"),
   )

Use ``Network.CUSTOM`` together with ``network_magic_number`` for a private
network.

This context evaluates Plutus script execution costs through the CLI, so
``evaluate_tx`` works without a separate evaluation service.

.. _ctx-yaci-devkit:

Yaci DevKit
-----------

`Yaci DevKit <https://devkit.yaci.xyz/>`_ runs a disposable local Cardano devnet,
which makes it the quickest way to exercise real transactions in tests.

.. code-block:: python

   from pccontext import YaciDevkitChainContext

   context = YaciDevkitChainContext(api_url="http://localhost:8080")

The devnet reports its own network parameters, so there is no ``network``
argument. Yaci DevKit has no PyCardano equivalent.

Two services are involved. ``api_url`` is Yaci Store; genesis, and the Plutus cost models
in ledger order, come from the DevKit admin API, which is taken to be port 10000 on the
same host unless ``admin_url`` says otherwise:

.. code-block:: python

   context = YaciDevkitChainContext(
       api_url="http://localhost:8080", admin_url="http://localhost:10000"
   )

Building a transaction that runs a Plutus script needs the devnet started with Ogmios
(``ogmios_enabled=true``), which is what Yaci Store evaluates scripts with.

.. _ctx-offline-transfer-file:

Offline transfer file
---------------------

For air-gapped signing. Instead of reaching the network, this context reads chain
data from a JSON file produced on an online machine, and "submitting" a
transaction appends it to that file for you to carry back.

.. code-block:: python

   from pathlib import Path
   from pccontext import OfflineTransferFileContext

   context = OfflineTransferFileContext(
       offline_transfer_file=Path("offline-transfer.json"),
   )

``submit_tx_cbor`` does not talk to a node. It records the signed transaction in
the file, along with a history entry, and writes the file back to disk. Move the
file to an online machine to submit for real.

Protocol parameters, genesis parameters and UTxOs are served from whatever the
file contains, so it is only as fresh as the last time it was updated online. The
transaction builder cannot know this, so a stale file yields a transaction that
is rejected at submission — refresh the file before signing anything
fee-sensitive.

This context has no PyCardano equivalent.

Extended queries
----------------

Beyond PyCardano's interface, every context here also answers stake, pool and
governance queries. Each has a default implementation on
:class:`~pccontext.backend.base.ChainContext` that raises
:class:`NotImplementedError` naming the context, so a backend implements only
what the service behind it can answer:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Query
     - Returns
   * - ``era``
     - The era the chain is in, as an :class:`~pccontext.enums.Era`.
   * - ``chain_tip``
     - :class:`~pccontext.models.chain_tip_model.ChainTip` — slot, block hash
       and height of the latest block.
   * - ``utxo(tx_input)``
     - A single UTxO and whether it has been spent, or ``None``.
   * - ``stake_address_info(addr)``
     - Registration, rewards, pool and DRep delegation for a stake address.
   * - ``stake_pools()``
     - Every registered pool.
   * - ``stake_pool_info(pool_id, strict)``
     - :class:`~pccontext.models.stake_pool_info_model.StakePoolInfo` — the
       pool's registered parameters and stake figures.
   * - ``kes_period_info(pool, op_cert)``
     - :class:`~pccontext.models.kes_period_info_model.KESPeriodInfo` — the
       counters needed to decide whether to rotate an operational certificate.
   * - ``treasury()``
     - The treasury balance in lovelace.
   * - ``drep_info(drep)``
     - A DRep's registration and voting power.
   * - ``gov_action_info(id)``
     - A governance action's lifecycle information.
   * - ``gov_action_votes(id)``
     - The action plus every vote against it, split by voter class.
   * - ``gov_actions_all()``
     - The same, for every active proposal.
   * - ``committee_member_info(cold=, hot=)``
     - A committee member's authorization and term.
   * - ``committee_state()``
     - Every member plus the active quorum threshold.
   * - ``drep_stake_distribution()``
     - Stake behind each DRep this epoch.
   * - ``spo_stake_distribution()``
     - Stake behind each pool this epoch.

Which backend answers what
~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 26 11 9 11 9 8 8 9

   * - Query
     - cardano-cli
     - Koios
     - Blockfrost
     - Ogmios
     - Kupo
     - Yaci
     - Offline
   * - ``era``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``chain_tip``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``utxo``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``stake_pools``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``stake_pool_info``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``kes_period_info``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes
   * - ``treasury``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes
   * - ``drep_info``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``gov_action_info``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``gov_action_votes``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``gov_actions_all``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - yes
     - yes
   * - ``committee_member_info``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes
   * - ``committee_state``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes
   * - ``drep_stake_distribution``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes
   * - ``spo_stake_distribution``
     - yes
     - yes
     - yes
     - yes
     - via wrapped
     - \-
     - yes

``cardano-cli``, Koios, Blockfrost and the offline transfer file answer all
fifteen. Kupo delegates everything to the context it wraps, so its row is
whatever that backend supports — including that backend's
:class:`NotImplementedError`.

Ogmios answers all fifteen as well. Two limits follow from the protocol rather
than the client — it cannot see a local operational certificate file, so the on-disk KES
counters stay unset, and ``governanceProposals`` returns only *live* proposals,
so a resolved action is absent rather than annotated and ``status`` is always
``None``.

Yaci DevKit answers nine. It indexes *events* rather than ledger state, so the
queries it does answer for pools and DReps are reconstructions from certificate
history — faithful for registration status, but it reports no stake figures at
all rather than inventing them. What it cannot answer has no source in the
index: the treasury, KES counters, committee membership and both stake
distributions.

The offline transfer file answers from what was captured, so its freshness is
the capture's. A section the capture never wrote raises rather than returning
empty — "the file has no committee section" and "the committee has no members"
are different facts.

Because unsupported queries raise rather than return ``None``, code that must
work across backends should either catch :class:`NotImplementedError` or pick a
backend it knows can answer:

.. code-block:: python

   try:
       state = context.committee_state()
   except NotImplementedError:
       state = None  # this backend cannot answer; fall back

Identifying a context
---------------------

Two properties describe a context itself rather than the chain:

.. code-block:: python

   context.name           # "Koios", "CardanoCli", ...
   context.context_type   # ContextType.ONLINE or ContextType.OFFLINE

``context_type`` is what distinguishes a context that reaches the network from
one answering out of a captured file, which matters when the freshness of an
answer affects whether a transaction will be accepted.

What every context supports
---------------------------

All seven implement the full PyCardano interface. The differences below are the
ones worth knowing:

.. list-table::
   :header-rows: 1
   :widths: 26 18 18 38

   * - Context
     - ``evaluate_tx``
     - ``submit_tx``
     - Notes
   * - Blockfrost
     - yes
     - yes
     -
   * - Koios
     - yes
     - yes
     -
   * - Ogmios
     - yes
     - yes
     -
   * - Kupo
     - delegated
     - delegated
     - Overrides UTxO and datum queries only.
   * - cardano-cli
     - yes
     - yes
     - Evaluation runs through the CLI.
   * - Yaci DevKit
     - yes
     - yes
     - ``genesis_param`` and ``last_block_slot`` come from the base class.
   * - Offline transfer file
     - no
     - writes to file
     - Submission appends to the JSON file instead of the network.

Using a context with PyCardano
------------------------------

A ``pccontext`` context is a PyCardano chain context, so it goes straight into
the transaction builder:

.. code-block:: python

   from pycardano import Address, TransactionBuilder, TransactionOutput
   from pccontext import KoiosChainContext

   context = KoiosChainContext()

   builder = TransactionBuilder(context)
   builder.add_input_address(Address.from_primitive("addr1..."))
   builder.add_output(
       TransactionOutput(Address.from_primitive("addr1..."), 2_000_000)
   )

   signed = builder.build_and_sign([signing_key], change_address=my_address)
   context.submit_tx(signed)
