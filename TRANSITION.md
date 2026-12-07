# From the old node manager to hypervm-manager

This document is for an engineer who knows the old HyperCycle node
manager (`hypercycle-development/node-manager`, version 0.4.8) and
wants to understand the new one.  It says what the new node keeps, what
it changes and why, where each old piece went, and what is not done.
It is the overview; the detail is in three other files:

- [COMPAT.md](COMPAT.md): the contract.  What the old node does on the
  wire, read from its code; the 22 defects found there; what a drop-in
  must keep; the new `/vm`.
- [README.md](README.md): how to run the node and its tests, file by file.
- [DRIVERS.md](DRIVERS.md): how to write a payment driver.

hypervm's own `NOTES.md` says why the work was done and what it was
meant to grow into.

## 1. The short version

The new node does what the old node did on the wire, for the clients
and AIMs that exist, and it runs code through
[hypervm](https://github.com/gcolvin/hypervm).  It is one process and
2,800 lines of Python in place of three processes, a MongoDB, a Docker
daemon and 10,300 lines.  The public clients work unchanged; the old
admin UI works unchanged; a node's identity (`signing.pem`,
`setup.json`) carries over by copying its config directory.

The old node was rebuilt rather than patched.  Its last commit needs
MongoDB, Docker and a chain to do anything; the working copy after it
does not start; and `/vm`, the one route hypervm needs, never worked.
Keeping the wire contract made the rebuild safe for what already talks
to a node.

|                 | Old node (0.4.8)                                                   | hypervm-manager                                                   |
|-----------------|--------------------------------------------------------------------|-------------------------------------------------------------------|
| Code            | 10,300 lines of Python in `node_controller/`, the UI, install scripts, migrations | 2,800 lines in `manager/`; a 240-line reference AIM; 1,300 lines of tests |
| Libraries       | Starlette, uvicorn, aiohttp, pymongo, web3, docker, ecdsa, canonicaljson, psutil | the standard library, `eth-account`, `ecdsa`             |
| Processes       | public, admin and merkle processes; MongoDB; the UI's server       | one process with two listeners; the UI's server if you want the UI |
| State           | MongoDB, database `node_manager`                                   | one SQLite file, `manager.db`                                     |
| Configuration   | `config.yaml` over 460 lines of defaults                           | `config.json` over 60 lines of defaults                           |
| AIMs            | Docker images the node pulls and runs, one container per slot on port 9000+slot | services the node calls at an address, one per slot; the node runs no containers |
| Payments        | drivers for Ethereum (web3), Binance, TODA micropay and `nullpay`, each parsing headers its own way | one driver interface; the node parses and checks; a `null` driver and an Ethereum stub |
| `/vm`           | 500 on every request                                               | runs the code through hypervm and signs a receipt                 |
| Identity        | `signing.pem`, `setup.json`                                        | the same files, the same derivations                              |
| Clients         | pyhypercycle-aim, hypc-js, mosaic                                  | the same, unchanged; the 2026 signing variant is accepted too     |
| Admin UI        | `controller_ui`                                                    | the same, pointed at the new admin listener                       |
| Tests           | one, for license freelancing                                       | 76: the contract, `/vm`, every admin route, the loops, the real client |

## 2. What did not change

The contract, COMPAT.md 14.1.  In short:

- The thirteen public routes, the OPTIONS catch-all and the CORS headers.
- The nonce: how it is made, hashed, checked and advanced, and the
  `next_nonce` / `next-nonce` headers.
- The two signature protocols, EIP-191 recovery, the lower-case
  address comparison.
- The `/aim` call step by step: the public and cost-only rules, the
  status codes, the error texts, the response headers in both spellings.
- The AIM interface: the manifest, the cost query with its two headers,
  the three headers forwarded to the AIM and the `aim-header-*` rule,
  the `costs` response header, `uri_cost` conversion.
- Balances, spend plans, charging, royalties.
- The computation receipt, byte for byte, SHA-1 signature included;
  the stored proof; the merklizer post.
- `signing.pem`, the hot wallet derived from it, `setup.json`.
- Gossip: `/nodes`, the seed hosts, the stored `/info` documents.

`manager/tests/test_compat.py` checks this list, one test class per
section of COMPAT.md.  `aim/reference_aim.py` is the first AIM written
to this interface as a reference; the old project had none.

## 3. What changed, and why

### 3.1 One process, one file of state

Old: three Starlette processes (public, admin, merkle) sharing one
MongoDB, started by shell scripts, plus the UI's server.  New: one
process with two listeners (public on `0.0.0.0:8000`, admin on
`127.0.0.1:8005`); the merkle process is a thread in it.  State is one
SQLite file whose tables are named after the old collections:
`balances`, `transactions`, `deposit_transactions`, `computations`,
`nodes`, `royalties`, `notifications`, `exchange_rates`.

Why: the three processes shared nothing but the database.  One process
and one file do the same with nothing to install, one thing to back
up, and a node that starts inside a test.

### 3.2 The node runs no containers

Old: the AIM loop and `DockerService` (770 lines) pulled images, ran a
container per slot with port 4000 published at 9000+slot, read the
image labels, restarted dead containers; three admin routes listed a
registry.  New: an AIM is a service at an address, given in the
configuration (`"aims": {"0": {"address": "127.0.0.1:4000", ...}}`)
or with `POST /add_aim`.  The labels the node reads (`royalty_fee`,
`royalty_addresses`, `passive_receipts`, `IS_PRIVATE`) are given with
the AIM instead of read from an image.  The health loop marks an AIM
`running` or `offline`.  Running the container is the operator's job,
or `docker-compose.yaml`'s.

Why: metering and receipts are the node's job; orchestration is not.
An AIM can now be a container, a process or another host, and the
tests run with no Docker.

### 3.3 Payments behind a four-method interface

Old: four drivers (`ethereum_pay` 557 lines with its 400-line client,
`toda_micropay` 337, `binance_pay` 42, `null_pay` 75), each parsing
the transaction headers its own way.  `nullpay` skipped the nonce and
the signature and returned a result without `sender` and `protocol`,
so every metered call under it crashed after the AIM had run and the
balance was charged (defect 13.4).

New: the node parses the headers, checks nonces and signatures, keeps
balances, charges, and writes receipts, the same for every driver.  A
driver answers four questions: where deposits go, is this deposit
real, did this sender sign this, how does the node sign
(`manager/drivers/__init__.py`, DRIVERS.md).  The `null` driver checks
everything but the chain and takes a deposit's amount from a
`tx-value` header, so the whole contract runs in the tests with no
chain.  The `ethereum` driver is a 37-line stub whose comment lists the
seven chain checks the old one made.  Binance and TODA are not carried
over; each would be one class per DRIVERS.md.

### 3.4 Crashes became answers

Old: 13 of the 22 defects in COMPAT.md 13 were unhandled exceptions,
sent as HTTP 500 with an HTML traceback.  New: a status and one line
of text on the same path.

| Old                                                         | New                                             |
|-------------------------------------------------------------|-------------------------------------------------|
| `/aim/x/...` or an empty slot: 500                          | 404 `No such AIM slot.`                         |
| `tx-protocol` other than 1 or 2: 500                        | 400                                             |
| a metered call under `nullpay`: 500 after charging          | the `null` driver's receipts work               |
| a non-public endpoint on the admin listener: 500 after the call | answers; records no receipt                 |
| the signature error echoed every request header             | it does not                                     |
| `next_nonce` for a new sender was hashed twice              | hashed once                                     |
| an AIM's non-JSON answer to a cost query: 500               | the AIM's answer is passed to the client        |

Kept on purpose, because clients and AIMs may depend on them: the
AIM's `costs` are charged whatever its status code; a charge that fails
after the call is 402 and the AIM's output is discarded; cost units are
not scaled (COMPAT.md 14.2, 16.2).

### 3.5 Both client generations are accepted

The 2026 mosaic client signs without `tx-id` and `tx-value`; the old
node signed every `tx-*` header.  The new node checks the old message
first and the 2026 one on failure, and records which one verified.
`spend_order` (what pyhypercycle-aim sends) and `tx-spend-order` (what
the old node read) are both read.

### 3.6 `/vm` works, through hypervm

Old: the handler called one method with the wrong number of arguments
and another that did not exist; `HyperVMService` was 25 lines and the
`HyperVMLoop` slept.  New (COMPAT.md 15): `POST /vm` with
`{"vm", "code", "stdin", "name"}`, signed like an `/aim` call, with a
cost query.  The code runs in hypervm, a separate C program the node
reaches over a socket with `manager/hypervm_client.py`, a copy of
hypervm's `client/hypervm.py`.  The price is
`per_call + per_second × seconds`.  The response carries hypervm's
result and a receipt: version 1, kind `vm`, the hashes and lengths of
the code, the stdin and both outputs, SHA-256, a deterministic
signature.  It is stored with the old receipts and listed by the new
admin route `GET /receipts`; it is not posted to a merklizer, whose
format is the old one.

The dependency runs one way: the manager needs hypervm; hypervm knows
nothing of the manager.

### 3.7 Loops: five real, five named

Real: AIM health, gossip, the monitor log, passive receipts, and
posting receipts to a merklizer when `merklizer_host` is set.  Named,
so that the configuration keys and the log names the UI lists match the
old node, and nothing runs: `oracle` (exchange rates from
CoinMarketCap), `royalty` (payout on chain), `upgrade`, `health`,
`deposits` (re-verification of pending deposits).  Dropped: the Uniswap
gas swaps, merklizer block replication and the HyperBox checks.

Why: each named loop needs a service outside the node (a rate oracle,
a chain, a release bucket); the dropped ones belong to the hosted
HyperBox product, which this node is not.

### 3.8 The admin API: every route answers

Every old admin path answers (COMPAT.md 11).  What the UI needs is
real: info, config, the AIMs, balances, transactions, notifications,
logs, monitoring, royalties, the delegate key.  What needs a merklizer,
a Docker registry, an upgrade bucket or the license flow answers
"not configured" in the shape the UI reads (README.md has the table).
New: `GET /receipts` and `POST /vm`.  `POST /add_aim` takes the AIM's
address.

### 3.9 Configuration

`config.json` over the defaults in `manager/config.py`.  The keys the
UI reads back keep their old names; `PATCH /config` merges into the
file and `POST /reset` re-reads it.  The YAML, the migrations and the
install scripts are gone.  A node moves by copying its config
directory: `signing.pem` and `setup.json` carry its receipt key, its
delegate key, its hot wallet and its license.

## 4. Where each old piece went

Line counts are of the old file at commit `70b0c902` and of the new
one.  "None" means the function has no counterpart in this node.

### The server

| Old                                                         | New                                                            |
|-------------------------------------------------------------|----------------------------------------------------------------|
| `controller_serve.py` (1,241): the routes, the three processes, CORS | `web.py` (180), `server.py` (93), `admin.py` (329), `__main__.py` (60) |
| `config.py` (463), `config.yaml`                            | `config.py` (123), `config.json`                               |
| `models.py` (208), MongoDB                                  | `db.py` (325), SQLite; the tables keep the collections' names  |
| `node_logger.py` (124), `services/logs_service.py` (154)    | `logs.py` (58): logs by name, as the UI lists them             |
| `util/key_class.py` (88), `file_storage.py` (60)            | `keys.py` (114): `signing.pem`, `setup.json`, both signatures, the hot wallet |

### Transactions and payments

| Old                                                         | New                                                            |
|-------------------------------------------------------------|----------------------------------------------------------------|
| `services/transaction_service.py` (856): nonces, signatures, balances, deposits | `auth.py` (124), `balances.py` (111), and `node.py` (306) for `/balance` and the `/aim` steps |
| `drivers/base_pay.py` (41), `drivers/ethereum_pay.py` (557), `clients/ethereum_client.py` (400) | `drivers/__init__.py` (134): the interface and the shared header parsing; `drivers/ethereum.py` (37): a stub; DRIVERS.md |
| `drivers/null_pay.py` (75), `clients/nullpay_client.py` (206) | `drivers/null_driver.py` (36); it checks nonces and signatures |
| `drivers/binance_pay.py` (42), `drivers/toda_micropay.py` (337) | None.  One class each per DRIVERS.md, if wanted              |
| `services/currency_service.py` (204): rates and conversion  | conversion in `aims.py`; rates are fixed in the configuration; the oracle loop is a named stub |
| `services/royalty_service.py` (71), `services/revenue_service.py` (116), `loops/royalty_loop.py` (234) | royalties booked in `balances.py`; `/royalties` and `/revenue` in `admin.py`; payout is `Driver.pay_royalties`, which sends nothing by default |
| `loops/deposits_loop.py` (60): retry pending deposits       | a named stub; pending deposits are registered, not retried     |

### AIMs

| Old                                                         | New                                                            |
|-------------------------------------------------------------|----------------------------------------------------------------|
| `services/aim_service.py` (601), `services/aim_processor_service.py` (265): manifest, cost query, the call, conversion, the receipt | `aims.py` (228), `receipts.py` (199), the call steps in `node.py` |
| `services/docker_service.py` (426), `loops/aim_loop.py` (343): images, containers, labels, passive receipts | the registry in `aims.py` (an address per slot); health and passive receipts in `loops.py` (212); no containers |
| `loops/aim_loop.py:run_socket_loop`, `services/relay_service.py` (113): the AIM-to-node socket, the HTTP relay | None                                                 |
| no reference AIM                                            | `aim/reference_aim.py` (238)                                   |

### Receipts, the merklizer, the VM

| Old                                                         | New                                                            |
|-------------------------------------------------------------|----------------------------------------------------------------|
| the receipt in `aim_processor_service.py`; `loops/merkle_loop.py` (402); `services/merklizer_service.py` (34) | `receipts.py`: the old receipt, passive receipts, the VM receipt, the post; `loops.py:post_receipts` |
| the proxied merklizer routes, the license flow, `test_freelancing.py` | answer "not configured"                                    |
| `loops/replicate_loop.py` (70): copy merklizer blocks       | None                                                           |
| `services/hypervm_service.py` (25), `loops/hypervm_loop.py` (17) | `vm.py` (164), `hypervm_client.py` (211), and hypervm itself |

### Nodes, monitoring, the rest

| Old                                                         | New                                                            |
|-------------------------------------------------------------|----------------------------------------------------------------|
| `loops/nodes_loop.py` (123), `services/node_service.py` (193) | gossip in `loops.py`; `/info` and `/nodes` in `node.py` and `server.py` |
| `services/monitor_service.py` (164), `services/health_service.py` (193) | the monitor log in `loops.py`; `/monitoring` in `admin.py`; the health loop is a named stub |
| `services/notification_service.py` (140), `events/` (117)   | `notifications` in `db.py`; `/notifications` in `admin.py`; a deposit writes one |
| `services/upgrade_service.py` (158), `update_loop.py` (33), `util/version.py` (66) | `/upgrade` answers "not configured"                     |
| `loops/uniswap_loop.py` (332), `services/hyperbox_service.py` (377), `services/node_value_service.py` (123), `services/email_service.py` (43) | None: gas swaps, the HyperBox, tilling value, email |
| `controller_ui/`                                            | unchanged; `VITE_BACKEND_URL_ADMIN=http://localhost:8005`      |
| `migrations/`, the install and start scripts, `docker-compose.yaml` (the app, a registry, MongoDB) | `Dockerfile`, `aim/Dockerfile`, `docker-compose.yaml` (hypervm, the AIM, the manager); not yet run |

## 5. What is not done

- The Ethereum driver is a stub.  Deposits on a chain are not verified;
  the hot wallet address is derived and shown; nothing is sent on
  chain, so royalties are booked and not paid.
- Pending deposits are registered and never re-verified.  With the
  `null` driver nothing is pending.
- Exchange rates are fixed in the configuration; there is no oracle.
- The merklizer post is built to COMPAT.md 10.3 and has never reached a
  merklizer.  The license flow is not built, so a node cannot get a
  license; on `mainnet` an `/aim` call without one answers 500 as the
  old node did.  Run on `testnet`.
- The Docker files are written and unrun.
- No running 0.4.8 node was available.  COMPAT.md was read from the
  code and checked against the three public clients.  If you have a
  running old node, the first thing to do is compare its answers with
  this node's; COMPAT.md says where each behaviour was read, so a
  disagreement is quick to settle.

## 6. Seeing it

    make test                                   # the contract and the rest, 76 tests
    HYPERCYCLE_CLIENT=<path to pyhypercycle-aim> make test   # the real client too

README.md "Quick start" runs a node with the reference AIM and hypervm
and shows the first calls; "The admin API and the old UI" points the
old UI at it.

## Status

A prototype, capped in this form on 6 December 2026.
