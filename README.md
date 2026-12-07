# hypervm-manager: a node manager built on hypervm

A drop-in replacement for the HyperCycle node manager.  It serves the
old public API (`/info`, `/nonce`, `/balance`, `/aim/<slot>/...`,
`/nodes`, ...) with the old nonce-and-signature scheme, the old AIM
interface and the old computation receipts, byte for byte; and it adds
`/vm`, which runs code the requester sends through
[hypervm](https://github.com/gcolvin/hypervm).  [COMPAT.md](COMPAT.md)
is the contract; `manager/tests` is that contract as tests.
[OVERVIEW.md](OVERVIEW.md) says what the node is, in plain words and
then in the calculus underneath.  [TRANSITION.md](TRANSITION.md) is
for an engineer who knows the old node: what is kept, what changed
and why, where each old piece went.

About 2,000 lines of Python, standard library plus two packages
(`eth-account` for EIP-191 signatures, `ecdsa` for the receipts).  One
process, two listeners, one SQLite file.  The only thing it takes from
hypervm is the client module, `manager/hypervm_client.py`, a copy of
hypervm's `client/hypervm.py`; hypervm itself knows nothing of this.

    client ──HTTP──▶ manager ──HTTP──▶ AIM (a container, a process, another host)
                        │
                        └──hypervm_client.py──▶ hypervm ──▶ hyper-python, hyper-rust

## Quick start

With hypervm checked out and built beside this repository (`../hypervm`):

    pip install -r requirements.txt
    make test                                   # 72 tests: COMPAT.md, /vm, admin, loops

    ../hypervm/build/hypervm /tmp/hypervm.sock ../hypervm/build/vmexec ../hypervm/build &    # the VM
    make aim &                                  # the reference AIM in slot 0, port 4000
    cp config.example.json config.json
    make run                                    # public :8000, admin 127.0.0.1:8005

Then, from another shell:

    curl -s http://127.0.0.1:8000/info | python3 -m json.tool
    curl -s http://127.0.0.1:8000/aim/0/manifest.json
    curl -s -H 'tx-driver: null' -H 'cost_only: 1' -d '{"a":2,"b":3}' http://127.0.0.1:8000/aim/0/add

A signed, metered call needs a key, a deposit, a nonce and a signature
(COMPAT.md 5 and 6).  `manager/tests/harness.py` has a `Client` that does
it the way the public clients do; the real `pyhypercycle-aim` client
works unchanged against this node (`manager/tests/test_public_client.py`).

## The pieces

| File                      | Does                                                              | COMPAT.md |
|---------------------------|-------------------------------------------------------------------|-----------|
| `manager/web.py`          | request, response, router, threaded server, CORS                   | 2         |
| `manager/server.py`       | the public routes                                                 | 3         |
| `manager/node.py`         | `/info`, the `/aim` call step by step, `/balance`                  | 3.1, 3.5, 7 |
| `manager/auth.py`         | nonces, protocol-1 and protocol-2 messages, EIP-191 recovery       | 5, 6      |
| `manager/drivers/`        | payment drivers: the interface, `null`, the `ethereum` stub        | 4, DRIVERS.md |
| `manager/aims.py`         | the AIM registry, manifest, cost query, the call, cost conversion  | 8         |
| `manager/balances.py`     | spend plans, charging, royalties                                   | 9         |
| `manager/receipts.py`     | the old receipt, passive receipts, the merklizer post, the VM receipt | 10, 15 |
| `manager/keys.py`         | `signing.pem`, both signatures, the hot wallet, `setup.json`       | 10.4      |
| `manager/vm.py`           | `/vm` through `hypervm_client.py`                                  | 15        |
| `manager/admin.py`        | the admin routes                                                  | 11        |
| `manager/loops.py`        | AIM health, gossip, monitor log, passive receipts, merklizer posts | 12        |
| `manager/logs.py`, `db.py`, `config.py` | logs by name, the SQLite schema, the configuration  |           |
| `aim/reference_aim.py`    | the reference AIM ([aim/README.md](aim/README.md))                 | 8         |

## Configuration

`config.json`, JSON over the defaults in `manager/config.py`; every key
is optional.  `config.example.json` shows the ones to look at:

- `node_address`: what other nodes and receipts call this node (`host:port`).
- `aims`: slot number → `{"address": "host:port", "image_name", "image_tag", "labels", "uri_cost"}`.
  Without Docker an AIM is a service at an address.  Labels and
  `uri_cost` mean what they meant (COMPAT.md 8.1, 8.5).
- `payment_engine.driver`: `null` or `ethereum` ([DRIVERS.md](DRIVERS.md)).
- `hypervm`: where hypervm listens (a socket path or `host:port`), the
  VM to use, and the price of a run.
- `config_dir`: where `signing.pem`, `setup.json`, `manager.db` and
  `logs/` live.  Keep `signing.pem`: it is the node's identity
  (COMPAT.md 10.4).
- `loops`: the period of each loop in seconds; 0 turns it off.

The admin route `PATCH /config` merges into the file; `POST /reset`
re-reads it.

## The admin API and the old UI

`127.0.0.1:8005` serves every route of the old admin listener
(COMPAT.md 11).  The old admin UI (`controller_ui` in the old
repository) works against it: point its `VITE_BACKEND_URL_ADMIN` at
`http://localhost:8005`.  Pages checked: Home, Info, AIMs, the AIM
detail page, Financials, Monitor, Logs, Settings.

What answers "not configured", in the shape the UI reads:

| Route                                               | Needs                     |
|-----------------------------------------------------|---------------------------|
| `/chypc_license`, `/license_status`, `/uptime_report` | a merklizer             |
| `/message/...`, `/signature` POST and DELETE, `/submit_license`, `/remove_license` | the license flow and a merklizer |
| `/list_aim_images`, `/list_image_tags`, `/search_aim_images` | a Docker image registry |
| `/upgrade` POST                                     | a release bucket          |
| `/revenue`                                          | returned `{}` in the old node too |

New admin routes: `GET /receipts` (the last receipts) and `POST /vm`.
`POST /add_aim` takes `{"name", "tag", "address", "slot"?, "labels"?,
"uri_cost"?}`; `address` is where the AIM listens.

## What is different from the old node

COMPAT.md section 16 lists it.  In short: the crashes of section 13
answer a status and a line of text; the null driver checks signatures;
`next_nonce` is always usable; the 2026 client's signature form is
accepted; receipts are also kept for VM runs; one process instead of
three; SQLite instead of MongoDB; JSON configuration instead of YAML.

## Docker

`Dockerfile` builds the manager; `aim/Dockerfile` the reference AIM;
`docker-compose.yaml` runs hypervm (from `../hypervm`), the AIM and the
manager together.  None of the three has been run yet on a machine with
Docker.

## Tests

    make test                         # or: python3 -m unittest discover -s manager/tests -t .

| File                    | Checks                                                   |
|-------------------------|----------------------------------------------------------|
| `test_compat.py`        | COMPAT.md sections 2 to 11, one class per section         |
| `test_vm.py`            | `/vm` against a real hypervm; needs its programs in `HYPERVM_DIR` (default `../hypervm/build`) |
| `test_admin.py`         | every admin route answers; the shapes the UI reads        |
| `test_loops.py`         | AIM health, gossip between two nodes, the monitor log, passive receipts |
| `test_public_client.py` | the real `pyhypercycle-aim` client; needs `HYPERCYCLE_CLIENT=<path>` and web3 |

The harness starts the reference AIM and the node in-process on
ephemeral ports with a fresh state directory per test class.

## Status

A prototype, capped in this form on 6 December 2026.  It passes its
tests against the reference AIM, a real hypervm and the unmodified
public client, and the old admin UI runs against it.  It has not faced
a real network, a merklizer or a chain; the ethereum driver is a stub
(DRIVERS.md says what the real one must check), and the Docker files
are unrun.
