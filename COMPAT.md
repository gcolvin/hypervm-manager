# COMPAT.md: the contract of the old node manager

This document states what the old HyperCycle node manager does on the
wire.  A replacement that does the same is a drop-in for the clients and
the AIMs that exist.  It is derived from the code.  No running old node
was available to check against.

Section 13 lists the defects found in the old code.  Section 14 says
what a drop-in must keep byte for byte, what it may change, and which
decisions were open.  Section 15 defines `/vm`, which is new.  Section
16 lists what this node, `manager/`, does differently from the old one.

## 1. Sources and conventions

### 1.1 Sources

The node side comes from `hypercycle-development/node-manager`, commit
`70b0c902` (2025-01-11), `config.VERSION = "0.4.8"`.  That is the last
upstream commit.  All file names below are relative to
`controller_backend/node_controller/`.

The working copy on the Mac is not that commit.  `controller_serve.py`
has uncommitted experimental edits: a `/hypervm` route, an import of
`loops/vm_loop.py` (a file that does not exist), and a misspelled
`JSONResponse` import.  That file cannot start.  This document uses the
committed file.  NOTES.md counts "seven public routes"; that count came
from the working copy.  The committed file has thirteen routes and an
OPTIONS catch-all (section 3).

The client side was confirmed against three public clients:

- `hypercycle-development/pyhypercycle-aim`, `hypercycle_client.py`
  (Python, signature protocol 2) and `servers.py` (the AIM-side helper).
- `hypercycle-development/hypc-js`, `hypc.js` (browser, MetaMask,
  signature protocol 1).
- `hypercycle-development/mosaic-companion`,
  `plugins/aim-nodes/shared/nodeManagerClient/` (TypeScript, protocol 2,
  2026).

The two newer clients mention node version `0.4.16` and seed-host
`/rpc/*` routes.  That code is not public.  Where the newer clients and
the old node disagree, this document says so.

### 1.2 Conventions

- "The node" is the old node manager.  "The client" is the program that
  calls the node.  "The sender" is the client's address, exactly as the
  client writes it.  "The AIM" is the container behind a slot.
- HTTP header names are case-insensitive.  The node reads them in lower
  case.  This document writes them in lower case.
- Amounts are integers in the smallest unit of a currency.  1 HyPC is
  1,000,000 units.  USDC is the same.  The code calls the unit "HyPC"
  and never divides.
- A "hash" is SHA-256 of UTF-8 bytes, written as 64 lower-case hex
  characters, unless stated otherwise.
- "Canonical JSON" is the output of the Python package `canonicaljson`
  (`encode_canonical_json`): keys sorted, no spaces, UTF-8.
- `500 (unhandled)` means the node raises a Python exception.  Starlette
  runs with `debug=True`, so the response is HTTP 500 with an HTML
  traceback.

## 2. Listeners

The node is three processes of `controller_serve.py`.  They share one
MongoDB database (default name `node_manager`), one `config.yaml`, the
file `setup.json` (called `FileStorage` in the code), and the key file
`signing.pem`.  The last three live in the config directory.

| Process      | Flag       | Bind        | Port (default)              | Routes      |
|--------------|------------|-------------|-----------------------------|-------------|
| public       | (none)     | `0.0.0.0`   | `node_port`, 8000           | section 3   |
| admin        | `--admin`  | `localhost` | `admin_port`, 8005          | section 11  |
| merkle       | `--merkle` | `localhost` | `merkling_port`, 8007       | `/info`     |

The admin UI is a separate static web app on port 8006.  It calls the
admin listener.

Every response from every listener carries these headers:

```
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, POST, OPTIONS
Access-Control-Allow-Headers: *
Access-Control-Allow-Credentials: false
```

## 3. Public routes

| Route                                                        | Methods     | Handler                          | Section |
|--------------------------------------------------------------|-------------|----------------------------------|---------|
| `/info`                                                      | GET         | `info_handler`                   | 3.1     |
| `/exchange_rates`                                            | GET         | `exchange_handler`               | 3.2     |
| `/nonce`                                                     | GET         | `nonce_handler`                  | 3.3, 5  |
| `/deposits`                                                  | GET         | `get_deposit_transaction_handler`| 3.4     |
| `/balance`                                                   | GET, POST   | `balance_handler`                | 3.5     |
| `/aim/{apath:path}`                                          | GET, POST   | `aim_handler`                    | 7       |
| `/vm`                                                        | POST        | `vm_handler`                     | 3.6     |
| `/nodes`                                                     | GET         | `get_nodes_handler`              | 3.7     |
| `/nodes`                                                     | POST        | `post_nodes_handler`             | 3.7     |
| `/message/{license_number}/{account_address}/{chypc_number}/{chain}` | GET | `get_message_handler`     | 3.8     |
| `/signature`                                                 | GET         | `get_signature_handler`          | 3.8     |
| `/submit_license`                                            | POST        | `post_freelance_license`         | 3.8     |
| `/remove_license`                                            | POST        | `remove_freelance_license`       | 3.8     |
| `/{path:path}`                                               | OPTIONS     | `options_handler`                | 3.9     |

Starlette matches routes in this order.  `/info` and `/nonce` name no
methods; Starlette's default for a function endpoint is GET (and HEAD).

### 3.1 `GET /info`

No request headers are read.  The query parameter `uptime` is read and
not used.  The response is JSON:

| Key                         | Value                                                     |
|-----------------------------|-----------------------------------------------------------|
| `status`                    | `"alive"`                                                 |
| `name`                      | `config.node_name`, default `"Hypercycle Node"`           |
| `address`                   | `config.node_address`, for example `"34.31.18.244:8000"`  |
| `node_version`              | `"0.4.8"`                                                 |
| `node_id`                   | `config.node_id`; default: first 16 hex of SHA-256 of `node_address` |
| `protocol_version`          | `"2"`                                                     |
| `network`                   | `"mainnet"` or `"testnet"`                                |
| `tm`                        | the payment driver's info, see below                      |
| `vm`                        | `{"version": "0.0.1"}`                                    |
| `aim`                       | `{"interface_version": "0.0.1", "aims": [...]}`, see 8.1  |
| `platform`                  | `"x86_64"` or `"arm64"`                                   |
| `hardware`                  | `memory`, `cpu_count`, `cpu_freq`, `disk_space`, `disk_space_free`, `gpu_count`, `gpus` |
| `priority`                  | `config.priority`, default 0                              |
| `license`                   | the license number from `setup.json`, or `null`           |
| `hypervm`                   | `{"version": "0.0.1"}`                                    |
| `geo_ip`                    | the node's public IP as a string (from api.ipify.org), or `null` |
| `accepting_currencies`      | `config.accepting_currencies`, default `["HyPC", "USDC"]` |
| `license_freelancing`       | the `config.license_freelancing` dict                     |
| `license_freelancing_active`| boolean                                                   |
| `share_number`              | only when `setup.json` holds one                          |
| `uptime_summary`            | only when licensed: the merklizer's summary plus `heartbeats` |
| `value`                     | only on a HyperBox: `{"tilling": ..., "revenue": ...}`    |

`tm` for the `ethereum` driver is
`{"network": "mainnet"|"sepolia", "driver": "ethereum", "version": "0.1.0", "address": <hot wallet address>}`,
plus `cold_address_royalty` when configured.  For the `nullpay` driver it
is `{"driver": "nullpay", "network": <config.network>, "version": "0.1.0", "address": <config.payment_engine.address>}`.
Clients read `tm.address` to know where to send tokens, and `tm.driver`.

The gossip loop of other nodes stores this whole document under the
node's address (section 12).

### 3.2 `GET /exchange_rates`

Returns a JSON list of the `exchange_rates` collection, at most 100
entries, without `last_status`.  Each entry is
`{"_id": "USD-HyPC", "rate": <float>, "last_updated": <unix time>, "network": <driver name>}`.
The list is empty when no oracle rate was ever fetched.

### 3.3 `GET /nonce`

Reads the request header `sender`.  With no `sender`, returns status 200
and `{"error": "Invalid sender header"}`.  Otherwise returns
`{"nonce": "<hash>"}`.  Section 5 defines the value.

### 3.4 `GET /deposits`

Query parameters: `sender` or `tx_id` (one is required; otherwise 400
`{"error": "Sender or transaction ID is required"}`), `status` (default
`"valid"`; also `"pending"`, `"timed_out"`), `sort` (default `-1`),
`page` (default 1), `page_size` (default 10).

With `tx_id`: returns `{"data": <one document or null>}`.  Without:
returns `{"data": [...], "total_count": <int>}`.  Status `valid` reads
the `transactions` collection (processed deposits); any other status
reads the `deposit_transactions` collection (pending deposits).  Each
document has `_id` (the chain transaction id), `sender`, `value`,
`status`, `registered_time`, `message`.  (The field list in the code
also names `currency_type\t`, with a literal tab, so `currency_type` is
never returned.)

### 3.5 `GET /balance` and `POST /balance`

Both read the transaction headers of section 4.  GET is a balance query:
the node parses the headers with `cost_only=True` and verifies nothing.
POST is a deposit claim: the node verifies the transaction `tx-id` on
the chain and credits the balance.  Both return:

```json
{
  "balance": {"<sender>": {"HyPC": 123000000, "USDC": 0}},
  "verified": "true" | "false",
  "verification_message": "<text>",
  "registered_deposit": "" | "Deposit registered: Waiting for confirmation",
  "latest_valid_tx": [["<tx id>", <registered_time>], ...]
}
```

`balance` is keyed by the sender as sent.  The inner dict is the
`currencies` field of the sender's `balances` document, or `{}`.
`verified` is a string, not a boolean.  `verification_message` values:

| Case                                        | `verified` | `verification_message`                       |
|---------------------------------------------|------------|----------------------------------------------|
| no `tx-driver` header (ethereum driver)     | `"false"`  | `"Missing driver (tx_driver)"`               |
| GET, with `tx-driver`                       | `"false"`  | `"cost_only"`                                |
| `currency-type` not in `accepting_currencies` | `"false"` | `"Node not accepting '<currency>'"`         |
| transaction valid, first time               | `"true"`   | `"Processed: Valid Payment"`                 |
| transaction already credited                | `"false"`  | `"Already processed"`                        |
| transaction not valid                       | `"false"`  | `"Verification failed: <driver message>"`    |

Ethereum driver messages after `Verification failed: ` are
`Fetched transaction id failed.`, `Failed to get tx receipt`,
`Failed to fetch block timestamp.`, `Transaction past grace period.`
(older than `config.grace_period`, default one year),
`Invalid value or from address`, `Invalid txn method.`,
`Txn receiver not node address.`, `Mismatched contract or from address.`

A valid deposit is an ERC-20 `transfer(address,uint256)` (selector
`a9059cbb`) of the `currency-type` token, sent from `tx-origin` to the
node's hot wallet (`tm.address` in `/info`), mined, with receipt status
1.  The amount credited is the `uint256` in the call data.  The credit
goes to the `tx-origin` address, not to `tx-sender`.  The response
`balance` is keyed by `tx-sender`.  A valid deposit also raises the
`Node_Deposit` event, which writes a notification for the admin UI.

A POST with a `tx-id` whose verification fails for any reason other
than `Already processed` is registered as a pending deposit
(`registered_deposit` set) and retried by the deposits loop.
`latest_valid_tx` lists the sender's most recent five pending-deposit
documents that reached status `valid`, newest first.

Under the `nullpay` driver, every POST is "Valid": the amount is the
`tx-value` header (default `"0"`), credited to `tx-origin` (default
`"nullpay"`), under the transaction id `tx-id` (default a random
`"np:<float>"`).  An amount of 0 gives `"Verification failed: Valid"`.

### 3.6 `POST /vm`

Not functional in the old node.  The handler calls
`TransactionService.verify_nonce_and_signature` with three arguments
(four are required) and `HyperVMService.find_vm_exce`, which does not
exist.  Every request ends in `500 (unhandled)`.  The route is a
placeholder for the VM.  The `pyhypercycle-aim` client expects a
WebSocket at `/vm/{slot}{uri}` with JSON messages
`{"status": "partial"|"return", "result": ...}`; no such route exists
in this version.  Section 15 defines what this node does on `/vm`.

### 3.7 `GET /nodes` and `POST /nodes`

GET returns `{"nodes": ["<host:port>", ...]}`: the `_id` of every
document in the `nodes` collection.  The query parameter `network`
filters on the stored `network` field.

POST takes a JSON body `{"address": "<host:port>"}`.  The node inserts
`{"_id": address, "last_updated": 0, "status": null, "dead_count": 0}`,
or resets `status` and `dead_count` of an existing entry.  It returns
`{"result": null}`.  Other nodes post themselves here when a seed node
does not list them (section 12).

### 3.8 License freelancing routes

These serve the license-tilling flow against the merklizer.  They are
listed for completeness; the shapes are:

- `GET /message/{license_number}/{account_address}/{chypc_number}/{chain}?read=0|1`
  returns `{"result": "<block_hash>;<node public key>;<license_number>;<account_address>;<chypc_number>;<chain>"}`,
  generated (`read=0`, the default) or read back from the
  `share_licenses` collection (`read=1`).  The node public key is the
  128-hex key of section 10.4.  `chain` is `"ethereum"` or `"cardano"`.
- `GET /signature` returns the whole content of `setup.json`.
- `POST /submit_license` with `{"message", "signature", "address", "stake_address"?}`
  posts the delegate key to the merklizer and stores the license in
  `setup.json`.  Only when `config.license_freelancing.enabled`.
- `POST /remove_license` with `{"message": "remove_<license>_<address>_<nonce>_<chain>", "signature"}`
  removes it.  The `nonce` is the sender's current `/nonce` value.

### 3.9 `OPTIONS` on any path

Returns 200, an empty body, the headers of section 2, and
`Access-Control-Max-Age: 86400`.

## 4. Transaction headers

The node reads payment and identity from request headers, never from
the body.  The payment driver parses them.  The `ethereum` driver reads:

| Header            | Meaning                                                  | Default |
|-------------------|----------------------------------------------------------|---------|
| `tx-sender`       | the sender; the balance account; the signer              | `""`    |
| `tx-origin`       | the chain address the deposit came from                  | `""`    |
| `tx-id`           | chain transaction id of a deposit                        | `""`    |
| `tx-hypc-program` | unused                                                   | `""`    |
| `tx-protocol`     | signature protocol, `"1"` or `"2"`                       | `"1"`   |
| `currency-type`   | currency of a deposit; must be in `accepting_currencies` | `""`    |
| `tx-driver`       | must be present, else `"Missing driver (tx_driver)"`     | `""`    |
| `tx-nonce`        | the nonce value (section 5)                              | `""`    |
| `tx-signature`    | the signature (section 6), hex, `0x` optional            | `""`    |
| `tx-spend-order`  | comma list of currencies to charge first (section 9)     | `""`    |
| `cost_only`, `cost-only` | any non-empty value: a cost query (section 7)     | absent  |
| `aim-header-<name>` | forwarded to the AIM as header `<name>` (section 8.4)  | —       |

The `nullpay` driver reads `tx-sender` (default `"nullpay"`),
`tx-origin` (default `"nullpay"`), `tx-protocol`, `tx-id`, `tx-value`,
and `currency_type` with an underscore (default `"HyPC"`).  It sets
`driver` to `"nullpay"`, ignores `tx-nonce`, and makes up a random
nonce.

The parsed result is `tx_obj`:
`sender, origin, program, protocol, currency_type, nonce, signature,
driver, value (int), raw_headers (all request headers)`, plus
`spend_order` under the ethereum driver.

Headers the clients send that the node does not read: `hypc-program`
(hypc-js, mosaic), `spend_order` and `tx-max-spend` (pyhypercycle-aim),
`isPublic` (all).  `isPublic` has no effect on the node; whether an
endpoint needs a signature comes from the manifest (section 7).

## 5. The nonce

Each sender has one nonce, stored in the sender's `balances` document
(`balances` collection on mainnet, `balances_testnet` otherwise,
`_id` = sender) under the field `nonce`.  The stored string is

```
"HYPC_" + sender + "_" + str(num) + "_" + str(random.random()) + "_" + str(time.time())
```

`num` starts at 0.  `str(random.random())` and `str(time.time())` are
Python's default formatting (for example `0.8444218515250481` and
`1736600000.123456`).

The client never sees the stored string.  `GET /nonce` returns its hash:
`{"nonce": sha256(stored string)}`.  If the sender has no nonce, the
node generates one with `num = 0`, stores it, and returns its hash.

The client sends that hash back as the `tx-nonce` header.  The node
accepts the request when `sha256(stored) == tx-nonce`, as strings.  So
the client must send the 64 lower-case hex characters unchanged.

After a request with a valid nonce and a valid signature, the node
stores a new nonce with `num + 1` and returns the hash of the new one in
the response headers `next_nonce` and `next-nonce`.  The client may use
that value for its next call without calling `/nonce` again.

The nonce advances whenever a request to `/aim/...` carries a valid
nonce and a valid signature.  This includes cost queries, public
endpoints and `manifest.json`: the check runs on every `/aim` request
before the node knows whether the endpoint needs it, and only its
failure is ignored there.  A request with no `tx-nonce`, a wrong nonce,
or a bad signature does not advance it.

Error cases, with the `next_nonce` header the node adds:

| Case                                   | Status | Body                                          | `next_nonce`                        |
|----------------------------------------|--------|-----------------------------------------------|-------------------------------------|
| `tx-nonce` does not match              | 400    | `Invalid nonce: [<tx-nonce as sent>]`         | hash of the stored nonce            |
| no nonce stored for the sender         | 400    | `Invalid nonce: [<tx-nonce as sent>]`         | the hash of the hash of a nonce generated now (defect 13.10) |
| signature does not verify              | 400    | see section 6.4                               | hash of the stored nonce            |

The sender string is case-sensitive everywhere: in `/nonce` (header
`sender`), in `tx-sender`, and as the `_id` of the balance document.
The three public clients send the same string in all places.  A client
that fetches the nonce with a checksummed address and calls with a
lower-case one gets `Invalid nonce`.

The sender string must not contain `_`: the node reads `num` as
`stored.split("_")[2]`.

Under the `nullpay` driver the nonce is not checked and not advanced
(section 6.5).

## 6. Signatures

### 6.1 What is signed, protocol 1

The message is the `tx-nonce` header value, exactly as sent: the 64-hex
nonce hash.

### 6.2 What is signed, protocol 2

The message is built from the request method, the request path, the
transaction headers, and the body:

```
"AIM ProtocolV2 Signature:\n" + METHOD + "\n" + URI + "\n"
+ for each selected header, in sorted order: NAME + ": " + VALUE + "\n"
+ if the body is not empty: "hash-body: " + sha256(body bytes)
```

- `METHOD` is the HTTP method in upper case: `GET` or `POST`.
- `URI` is the request path with the query string:
  `request.url.path + "?" + request.url.query` when there is a query,
  else `request.url.path`.  For example `/aim/0/predict` or
  `/aim/0/search?q=cat`.  No scheme, no host.
- The selected headers are those whose lower-case name matches one of
  these regular expressions, in `re.match` sense (anchored at the start):
  `^tx-`, `^currency-type$`, `^cost_only$`, `^cost-only$`, `^ispublic$`,
  `^aim-header-`; except `tx-signature` and `tx-signed-headers`.
- Names are lower case.  The sort is Python `sorted()` over the
  lower-case names (byte order).  `VALUE` is the header value as sent.
- Each header makes one line ending in `\n`.  Send each header once; a
  repeated header produces a repeated line with the first value.
- `hash-body` is appended only when the body is not empty, and has no
  trailing newline.  For GET the node discards the body, so GET never
  has a `hash-body` line.  The hash is over the raw body bytes.
- The message must contain a `tx-nonce` line; otherwise the signature
  fails.

Example.  A `POST /aim/0/predict` with body `{"text":"hi"}` and headers
`tx-sender: 0xAbC…`, `tx-origin: 0xAbC…`, `tx-nonce: 9f86…`,
`tx-protocol: 2`, `currency-type: USDC`, `tx-driver: ethereum`,
`content-type: application/json` signs:

```
AIM ProtocolV2 Signature:
POST
/aim/0/predict
currency-type: USDC
tx-driver: ethereum
tx-nonce: 9f86…
tx-origin: 0xAbC…
tx-protocol: 2
tx-sender: 0xAbC…
hash-body: 3c6e…
```

(`content-type` is not selected.)

The `pyhypercycle-aim` client builds exactly this.  The `mosaic`
client differs: it leaves `tx-id` and `tx-value` out of the signed
headers.  Against this node a request that carries `tx-id` and is
signed the mosaic way fails.  That client targets a newer node.

### 6.3 Verification

The node strips `0x` from `tx-signature`, decodes hex, and recovers the
signer with `eth_account`: `recover_message(encode_defunct(text=message), signature=...)`.
That is EIP-191 personal-sign:
`keccak256("\x19Ethereum Signed Message:\n" + len(message) + message)`,
secp256k1, 65-byte `r||s||v`, `v` 27 or 28.  The recovered address,
lower-cased, must equal `tx-sender` lower-cased.  Any exception counts
as a failed signature.

Verification happens before the public/cost-only decision and before
the nonce check.  Its result is only used when the endpoint needs it.

### 6.4 The signature error

Status 400.  The body is text:

```
Signature invalid for nonce
expected message: <the message of 6.1 or 6.2>
sender: <sender>
signature: <signature as sent>
tx_obj <Python repr of tx_obj>
```

The `tx_obj` repr includes `raw_headers`, so the error echoes every
request header.  Headers `next_nonce` and `next-nonce` carry the hash
of the stored nonce (unchanged).

### 6.5 Drivers

The ethereum driver verifies as in 6.3.  The `nullpay` driver accepts
every signature, skips the nonce check, and returns
`{"signature_valid": true, "next_nonce": <its random nonce>, "message", "signature"}`;
this dict lacks `sender` and `protocol` (defect 13.4).

A `tx-protocol` other than `"1"` or `"2"` ends in `500 (unhandled)`.

## 7. The `/aim` call, step by step

The route is `/aim/{apath:path}`, methods GET and POST.  `apath` is
`<slot>/<path>[?query]`.  The node does these steps in this order.

1. **Body.**  For POST, PUT, PATCH the body must parse as JSON, else
   400 with text body `Invalid request JSON body: <json error>`.  For
   GET the body is set to `None`.
2. **Headers.**  `cost_only` is the value of header `cost_only`, or of
   `cost-only` when the first is absent; any non-empty value is true.
   The transaction headers are parsed (section 4).  When `tx-driver` is
   missing, `verified = "false"` and
   `message = "Missing driver (tx_driver)"`; the request continues.
3. **Balance.**  The sender's `currencies` dict is read.
4. **Signature check.**  `verify_nonce_and_signature` runs with the
   method, the path with query, and the body (section 6).  The result
   is kept.
5. **Slot and path.**  From the URL after `/aim/`: `slot` is
   `int(first segment)`; `aim_seg` is the rest, query included; the
   manifest lookup uses `aim_seg` without the query.  A non-numeric
   slot ends in `500 (unhandled)`.
6. **Manifest.**  The node fetches `GET http://localhost:<aim_start_port+slot>/manifest.json`
   from the AIM with no headers, every call.  An empty slot ends in
   `500 (unhandled)`.  It finds the endpoint whose `uri` equals
   `"/" + aim_seg-without-query` (exact string match; no path
   parameters).  If that endpoint has `is_public` true, the call is
   public.  If the endpoint has `private_endpoint` true, or the AIM's
   image label `IS_PRIVATE` is set, and the call came in on the public
   listener: 403, text body `Endpoint is private.`, headers
   `next_nonce`/`next-nonce`.  An endpoint not in the manifest is
   treated as not public; the call still goes to the AIM.
7. **Public override.**  If `aim_seg == "manifest.json"` or
   `cost_only`, the call is public.
8. **Signature gate.**  If the call is not public and step 4 produced
   an error: 400, the error text as body, headers `next_nonce`/`next-nonce`.
9. **License gate.**  If `config.network == "mainnet"` and `setup.json`
   has no `license_number`: 500, text body
   `Node does not have an assigned license`, headers `next_nonce`/`next-nonce`.
10. **Cost query.**  Unless the call is public and not `cost_only`, the
    node asks the AIM for the cost (section 8.3) and converts it
    (section 8.5).  For a public, non-cost-only call the estimate is
    `{"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}}` without asking.
11. **Cost-only answer.**  If `cost_only`: status 200, body the
    converted estimate as JSON, for example
    `{"HyPC": {"min": 0, "max": 10, "estimated_cost": 2}}`,
    `Content-Type: application/json`.  The node does not call the
    AIM's endpoint and does not charge.  (The nonce advanced in step 4
    if the request carried a valid nonce and signature.)  Go to step 17.
12. **Minimum balance.**  If the sender's total balance, all accepted
    currencies converted to HyPC, is below the estimate's `min`:
    402, text body `Insufficient balance.`, `value_used`
    `{"HyPC": {"used": 0}}`.  Go to step 17.
13. **The call.**  The node forwards the request to the AIM
    (section 8.4) and builds the computation receipt (section 10) when
    the call is not public and not on the admin listener.  A connection
    failure gives 500 with text body `AIM connection error: <traceback>`
    (for a public endpoint; for a metered one the handler then fails on
    the empty receipt, and the answer is `500 (unhandled)`).  The AIM's
    status code becomes the response status, whatever it is.
14. **Cost used.**  The AIM's `costs` response header is parsed and
    converted (section 8.5) to `value_used = {"HyPC": {"used": N}}`.
15. **Manifest filter.**  If `aim_seg == "manifest.json"` and the call
    is on the public listener, endpoints with `private_endpoint` true
    are removed from the returned JSON.
16. **Charge.**  The node charges `value_used` to the sender
    (section 9).  If the charge fails and the call is not public, or
    the AIM answered 402: status 402, body `Insufficient balance.`,
    `value_used` `{"HyPC": {"used": 0}}`.  The AIM's result is
    discarded; the AIM did the work.  If the charge succeeds and the
    call is not public, the receipt is stored for the merklizer
    (section 10.3).  A public endpoint that reports a cost is charged
    when the balance covers it and served free when it does not.
17. **Response.**  Headers are the AIM's response headers (all of
    them, `Content-Length` removed), plus the node's, each under two
    spellings:

    | Header                                        | Value                                                |
    |-----------------------------------------------|------------------------------------------------------|
    | `value_used`, `value-used`                    | JSON, `{"HyPC": {"used": N}}`; on a cost query `{"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}}` |
    | `verified_input_tx`, `verified-input-tx`      | `"true"` or `"false"` from step 2                    |
    | `verification_message`, `verification-message`| the message from step 2                              |
    | `registered-deposit-tx`                       | always `""` (defect 13.6)                            |
    | `latest-valid-tx`                             | JSON list, as `latest_valid_tx` in 3.5                |
    | `next_nonce`, `next-nonce`                    | after a valid check: the hash of the new nonce; after a failed one: the value of section 5's table; `""` with no sender |

    The media type is the AIM's `Content-Type` when present, else
    `text/plain`.  The body is the AIM's body as text.

The text error bodies of steps 1, 6, 8 and 9 are sent as
`Content-Type: text/html; charset=utf-8` (the default of the node's
`CORSResponse`).  The 402 of step 12 is `text/plain`.  The 402 of step
16 keeps the AIM's `Content-Type`, since the AIM's headers are already
in the response.

Only GET and POST reach the AIM.  The route accepts no other method.

Clients that need a signature compute it over the headers of their own
request; `cost_only` requests and `manifest.json` requests need no
nonce and no signature, and the public clients send none.

## 8. The AIM interface

### 8.1 The slot and the container

An AIM is a Docker image, listed in the `aims` collection under
`_id = port`, where `port = config.aim_start_port + slot`
(default `9000 + slot`, slots 0 to 100).  The node runs the container as
`HYPC_<node_id>_<port>` with the container's port `4000/tcp` published
on the host at `<port>`, `auto_remove`, and the environment stored in
the AIM document.
The AIM must serve HTTP on port 4000 inside the container.  The node
talks to it at `http://localhost:<port>`.

The AIM document, as `/info` and the admin API show it (`_id` replaced
by `slot`):
`slot, image_id, image_name, image_tag, status` ("offline", "starting",
"downloading", "running", "virtual"), and optionally `tries`, `labels`,
`container_id`, `uri_cost`, `virtual`, `whitelisted`, `gpus`,
`last_passive_call`.  `environment` is never shown.

Image labels the node reads (a value starting with `= ` has that prefix
removed):

| Label               | Use                                                               |
|---------------------|-------------------------------------------------------------------|
| `IS_PRIVATE`        | every endpoint of this AIM is private on the public listener      |
| `royalty_fee`       | integer out of 1000; the AIM author's share of each charge        |
| `royalty_addresses` | JSON list of `{"driver", "network", "address"}`                   |
| `passive_receipts`  | JSON `{"uri", "period"}`; see 10.2                                 |
| `GPUS`, `GPU_MEMORY`, `TOTAL_GPU_MEMORY` | GPU needs: `"1"`, `"1+"`, `"1-2"`; `"8GB"`   |
| `ENV_VARS`          | `KEY=value;KEY=value` defaults                                    |
| `EXTRA_PORT_ENV`    | comma list of env names whose values are extra ports to publish   |
| `PERSIST_VOLUME`    | mount a volume at `/container_mount`                              |
| `CAP_ADD`, `PRIVILEGED`, `CPU_SHARES` | container options                               |

### 8.2 `manifest.json`

`GET /manifest.json` on the AIM returns JSON.  The node reads only
`endpoints`, a list, and in each endpoint only `uri`, `is_public`, and
`private_endpoint`.  The `pyhypercycle-aim` helper writes the rest for
documentation:

```json
{
  "name": "Example", "short_name": "example", "version": "0.1",
  "documentation_url": "...", "license": "Open", "terms_of_service": "",
  "author": "...",
  "endpoints": [
    {
      "uri": "/model",
      "input_methods": ["GET", "POST"],
      "input_query": "", "input_headers": {}, "input_body": {"text": "<Text>"},
      "output": "<JSON>",
      "currency": "USD",
      "price_per_call": {"estimated_cost": 0, "min": 0, "max": 0.1},
      "price_per_mb":   {"estimated_cost": 0, "min": 0, "max": 0.1},
      "documentation": "Take a call",
      "example_calls": [{"body": {"text": "hi."}, "method": "POST",
                         "query": "", "headers": "", "output": {"output": "hello there."}}],
      "is_public": false,
      "private_endpoint": false
    }
  ]
}
```

The manifest is public: anyone can `GET /aim/<slot>/manifest.json` on
the node.  Endpoints with `private_endpoint` true are removed from that
copy.

### 8.3 The cost query

Before a metered call, and for every cost query, the node sends the
same method and body to the AIM's endpoint with two headers of its own:

```
tx-sender: <sender>
cost_only: 1
```

(plus what `aiohttp` adds: `Host`, `Accept: */*`, `Accept-Encoding`,
`User-Agent`, and for POST `Content-Length` and
`Content-Type: application/octet-stream`.)

The AIM must answer JSON with a `costs` list:

```json
{"costs": [{"currency": "HyPC", "min": 0, "max": 10, "estimated_cost": 2},
           {"currency": "ProcessingUnits", "min": 0, "max": 10, "estimated_cost": 2}]}
```

`currency` names either a real currency (`HyPC`, `USD`, `USDC`) or an
abstract unit that the node operator maps to a currency in `uri_cost`
(section 8.5).  A response without `costs`, or not JSON, ends in
`500 (unhandled)`.  The AIM's status code is ignored here.

The AIM must not use `Content-Type` to decide whether the body is JSON:
the node never passes the client's, and `aiohttp` says
`application/octet-stream`.  The same holds for the call of 8.4.

(The `/queue` helper in `pyhypercycle-aim/servers.py` answers a cost
query with a flat object, `{"min": 0, "max": 0, "estimated_cost": 0, "currency": ""}`.
That is not what this node reads.  Follow the node.)

### 8.4 The call

The node sends `GET` or `POST http://localhost:<port>/<aim_seg>` where
`aim_seg` is the path after the slot, query string included.  The body
is the client's body bytes, unchanged, for POST.  The headers are:

```
tx-sender: <sender>
hypc_user: <sender>
hypc_is_private: ""        (or "1" when the call came in on the admin listener)
<name>: <value>            for each client header aim-header-<name>
```

Nothing else of the client's request is forwarded: not its
`Content-Type`, not `Accept`, not the nonce or the signature.  (The
`aiohttp` headers of 8.3 are added here too.)  An AIM that needs a
header from the client must have the client send it as
`aim-header-<name>`.  Header names after `aim-header-` arrive in lower
case.

`hypc_user` is how the AIM learns who is calling; the helper
`BaseServer.get_user_address` reads it.  On a public endpoint the AIM
still receives it (the node sends it on every call), although the node
has not verified it.

The AIM answers with any status, any headers, any body.  The node reads
the response header `costs`: a JSON list `[{"currency": "HyPC", "used": 3}, ...]`;
default `[]`.  The helper `JSONResponseCORS(data, costs=[...])` sets
it.  The AIM's body is decoded as text and returned to the client as is.

### 8.5 Cost conversion

`get_vm_cost` turns the AIM's list into HyPC.  The AIM document may hold
`uri_cost`, set by the admin API:

```json
{"uri_cost": {
   "/model":  {"ProcessingUnits": {"currency": "HyPC", "multi": 1},
               "USD": {"currency": "USD", "fixed": 0.25}},
   "default": {"HyPC": {"currency": "HyPC", "multi": 1.2, "add": 5}}}}
```

For each entry of the AIM's list (first occurrence of a currency wins),
the node looks up a rule under the endpoint's uri, then under
`default`, else uses `{"currency": <same name>, "multi": 1}`.  A rule
maps the amount to `rule.currency`: `fixed` sets the amount; otherwise
`multi * amount + add`.  Every currency named in the two rule sets is
added to the list with amount 0 first, so a `fixed` rule applies even
when the AIM did not mention that currency.  Amounts are summed per
target currency, and every target other than HyPC is converted to HyPC
with `CurrencyService.convert_amount`: `config.currency_exchange["X-HyPC"]`
with `type: fixed, rate: r` gives `int(r * amount)`; `type: oracle` uses
the `exchange_rates` collection; an unknown pair gives 0.  The result is
`{"HyPC": {"min", "max", "estimated_cost"}}` for a query and
`{"HyPC": {"used"}}` after a call.

Nothing scales the AIM's numbers to units.  An AIM that says
`"used": 1` is charged 1 unit, one millionth of a HyPC, unless a
`uri_cost` rule multiplies it.

## 9. Balances, charging and royalties

The balance document, collection `balances` (mainnet) or
`balances_testnet`:

```json
{"_id": "<sender>", "currencies": {"HyPC": 123000000, "USDC": 5000000}, "nonce": "HYPC_..."}
```

Charging (`decrease_balance`) takes `value_used["HyPC"]["used"]` and
builds a spend plan: currencies in the order of `tx-spend-order`
(comma list), then the rest of `config.accepting_currencies`; each
currency pays what it can at its exchange rate until the amount is
covered.  If the plan does not cover the amount, the charge fails
(402).  If the amount is 0, nothing is written and the charge succeeds.
The write is one conditional update: `$inc` of every planned currency,
guarded by `currencies.<c> >= planned` for each, so two concurrent
calls cannot overdraw.

Royalties are internal bookkeeping in the `royalties` collection, not
on the wire: `royalty_fee`/1000 of each charge goes to the AIM author's
address from `royalty_addresses` (matching driver and network); the
rest goes to `NODE_OPERATOR`, or is split with the configured cold
address.  The admin routes `/royalties` and `/revenue` read it.

## 10. The computation receipt

### 10.1 What the node records

For every metered call (not public, not `cost_only`, not on the admin
listener), `AIMService.forward_request` builds a receipt from the
request as sent to the AIM and the response as received.  Bodies are
not included; their lengths are.

```
input_msg  = "\n".join([
    node_address + "/" + str(slot) + "/" + aim_seg,   # e.g. "34.31.18.244:8000/0/predict?q=1"
    tx-nonce,                                          # the client's nonce hash, as sent
    driver,                                            # e.g. "ethereum"
    str(ObjectId()),                                   # a fresh BSON ObjectId, 24 hex chars; a salt
    canonical_json(headers sent to the AIM),           # the dict of 8.4, e.g. {"hypc_is_private":"","hypc_user":"0x..","tx-sender":"0x.."}
    str(len(body bytes)) or "0",                       # request body length
])
input_hash = sha256(input_msg)

output_msg = "\n".join([
    str(status_code),                                  # the AIM's status, e.g. "200"
    canonical_json(dict(AIM response headers)),        # names as the AIM sent them
    str(len(response text)),                           # response length in characters
])
output_hash = sha256(output_msg)

compute_message = input_hash + " " + output_hash       # one space
compute_hash    = sha256(compute_message)

worker_sig = [public_key_hex, sign(compute_hash as UTF-8 bytes)]
timestamp  = time.time()                               # after the call; a float
```

`node_address` is `config.node_address`, host and port, no scheme.
`aim_seg` includes the query string.  The ObjectId is not stored on its
own; it lives in `input_msg`.

The signature is ECDSA over secp256k1 with the node key of 10.4, made
with the Python `ecdsa` package at its defaults: the hash function is
**SHA-1** (`SigningKey.from_pem` default), a random `k`, and the
signature is `r || s`, 32 bytes each, as 128 lower-case hex characters.
The signed data is the 64-character hex string `compute_hash`, as
ASCII bytes, hashed again with SHA-1 inside ECDSA.  The signature is not
deterministic; two receipts of the same call differ.  `public_key_hex`
is the 64-byte uncompressed point `X || Y`, 128 hex characters, no `04`
prefix.  If the key file cannot be read, both strings are empty.

To verify a receipt: recompute `input_hash` and `output_hash` from
`input_message` and `output_message`; check `compute_message` and
`_id`; verify the ECDSA signature of `_id` (as ASCII bytes, SHA-1) with
`worker_signature[0]` as an `ecdsa.VerifyingKey.from_string` key on
`SECP256k1`.

The in-memory object has `_id`, `input_hash`, `output_hash`,
`compute_hash`, `input_msg`, `output_msg`, `compute_msg`, `worker_sig`,
`timestamp`.

### 10.2 Passive receipts

If an AIM's image has the label `passive_receipts`, the AIM loop calls
`GET http://localhost:<port><uri>` (default `/passive_receipts`) every
`period` seconds (default 86400) with no headers and builds a receipt
with a different input message:

```
input_msg = "\n".join([
    node_address + "/" + str(slot) + "/" + uri,
    canonical_json({"passive": true}),                 # the literal {"passive":true}
    sha256(str(random.random())),                      # a random nonce
    json.dumps({"timestamp": timestamp}),              # e.g. {"timestamp": 1736600000.12}
])
```

`output_msg` is as in 10.1 but with the full response text in place of
its length.  The rest is the same.  The requester signature in the
stored proof (10.3) is then the node's hot wallet signing the empty
string, protocol `""`, and `value_used` is `{}`.

### 10.3 The stored proof and its posting

`AIMProcessorService.queue_computation_proof` stores, in the
`computations` collection:

```json
{
  "_id": "<compute_hash>",
  "timestamp": <float>,
  "compute_message": "<input_hash> <output_hash>",
  "worker_signature": ["<public_key_hex>", "<signature_hex>"],
  "input_message": "<input_msg>",
  "output_message": "<output_msg>",
  "node": {"address": "<node_address>", "license": <license_number or null>, "share": <share_number or null>},
  "value_used": {"HyPC": {"used": N}},
  "input_signature": {
    "message": "<the message the client signed, 6.1 or 6.2>",
    "signature": "<tx-signature as sent>",
    "sender": "<sender>",
    "protocol_version": "1" | "2"
  },
  "posted": false
}
```

The merkle process posts to the merklizer once per block.  It builds
`data` = the node's `/info` document in `mini` form (`status` and
`network` removed; `tm`, `vm`, `aim` set to `null` when
`config.basic_info`), adds `data["computations"]` = every proof with
`posted: false`, each with `_id` renamed to `compute_hash` (the copy
keeps its `posted: false` field), and marks them posted in the
database.  Then:

```
data_hash = sha256(canonical_json(data))
message   = data_hash + ";" + block_hash
sig       = sign(message as UTF-8)                      # same key and method as 10.1
POST http://<merklizer_host>/hash/<license_number>
body: {"data": data, "data_hash": data_hash, "sig": sig, "block_hash": block_hash}
```

A proof is posted once.  Nothing is posted without a license.

### 10.4 The node key

`signing.pem` in the config directory holds a secp256k1 private key in
SEC1 PEM (`-----BEGIN EC PRIVATE KEY-----`), written by the Python
`ecdsa` package.  The node generates it on first start.  Three things
derive from this one file:

- The receipt and merklizer signing key (10.1, 10.3) and the public key
  that the admin route `/delegate_key` returns and that goes into the
  license message of 3.8.
- The Ethereum hot wallet: the private key is
  `sha256(<text of signing.pem>)`, as 64 hex characters, unless
  `config.payment_engine.private_key` is set.  Its address is
  `tm.address` in `/info` and the receiver of deposits.

A drop-in that reuses an existing node's `signing.pem` keeps the node's
receipt identity, its license delegate key, and its hot wallet.

## 11. Admin routes

All on `localhost:8005`.  All return JSON with the CORS headers.  The
admin UI uses them.  Step 5 of the plan decides which ones a drop-in
makes real.

| Route                                                        | Methods     | Does                                                        |
|--------------------------------------------------------------|-------------|-------------------------------------------------------------|
| `/info`                                                      | GET         | as 3.1                                                      |
| `/aim/{apath:path}`                                          | GET, POST   | as section 7, with `hypc_is_private: 1`, private endpoints allowed, no receipt (defect 13.5) |
| `/exchange_rates`                                            | GET         | as 3.2                                                      |
| `/balances`                                                  | GET         | `{"native_currency_symbol", "node_balance", "users_balance", "royalties"}` |
| `/balances/hotwallet`                                        | GET         | `{"is_low_currency_balance", "balance", "address"}`         |
| `/transactions`                                              | GET         | `{"data": [...], "total_count"}`, paginated; `sort`         |
| `/chypc_license?license=N`                                   | GET         | proxied from the merklizer                                  |
| `/license_status/{license_number}`                           | GET         | proxied from the merklizer; `dead` becomes `waiting` for 10 minutes after a posting |
| `/uptime_report/{license_number}`                            | GET         | proxied from the merklizer                                  |
| `/delegate_key`                                              | GET         | `{"result": "<public_key_hex>"}` (10.4)                     |
| `/message/{license_number}/{account_address}/{chypc_number}` | GET         | as 3.8, chain guessed from the address                      |
| `/message/{license_number}/{account_address}/{chypc_number}/{chain}` | GET | as 3.8                                                  |
| `/signature`                                                 | GET         | the content of `setup.json`                                 |
| `/signature`                                                 | POST        | `{"message", "signature", "address", "stake_address"?}`: register the license |
| `/signature/{license_number}`                                | DELETE      | drop the license (freelancing only)                         |
| `/list_aim_images?keyword=`                                  | GET         | images in the configured registry                           |
| `/list_image_tags/{image_name}`                              | GET         | `{"result": [{"tag"}]}`                                     |
| `/search_aim_images`                                         | GET         | returns nothing (handler is `pass`)                         |
| `/list_aims`                                                 | GET         | list of AIM documents (8.1)                                 |
| `/list_aim/{aim_name}`                                       | GET         | one AIM document by slot number, or 404 `{"error": "aim not found"}` |
| `/add_aim`                                                   | POST        | `{"name", "tag"?, "port"?, "environment"?, "virtual"?, "whitelisted"?}`; the document, or 409 `{"error"}` |
| `/aim_env/{aim_slot}`                                        | GET         | `{"environment": {...}}`, the hidden environment (the UI reads `.environment`) |
| `/list_aim_labels/{aim_slot}`                                | GET         | the image labels                                            |
| `/update_aim/{aim_slot}`                                     | POST        | `{"uri_cost"?, "env"?}` → `{"status": "ok"}`                |
| `/retry_aim/{aim_slot}`                                      | POST        | stop and restart → `{"status": "ok"}`                       |
| `/remove_aim/{aim_slot}`                                     | POST        | `{"status": "ok"}`                                          |
| `/config`                                                    | GET, PATCH  | GET: `config.generate_summary()`; PATCH: merge into `config.yaml`, set cookie `node_reset_pending` |
| `/logs`, `/logs/{log_name}`                                  | GET         | `num_lines`, `skip`                                         |
| `/upgrade`                                                   | GET, POST   | `{"available_version"}`; POST `?version=` runs the upgrade  |
| `/monitoring`                                                | GET         | hardware and container status                               |
| `/reset`                                                     | POST        | restarts the system service                                 |
| `/royalties`, `/royalties/{royalty_wallet_address}`          | GET         | `{"royalties": {...}, "royalty_calls"}`; `?driver=&network=` |
| `/revenue`                                                   | GET         | revenue summary                                             |
| `/notifications`                                             | GET, PATCH  | paginated list; PATCH `{"ids": [...]|"all", "read": bool}`  |

## 12. Loops

The public process runs these tasks.  None of them is on the wire of
the public API except where noted.

| Loop                  | Does                                                                        |
|-----------------------|-----------------------------------------------------------------------------|
| `NodesLoop`           | gossip: reads `/info` and `/nodes` from `config.seed_hosts` (default `3.17.97.74:8000`), posts `{"address": node_address}` to `/nodes` of each seed when absent, then polls one known node per second, stores its `/info` under its address with `status: alive`, marks a non-answering node `dead`, drops it after three misses |
| `AIMLoop`             | pulls images, starts and restarts containers, records labels and container ids, calls passive receipts (10.2) |
| `AIMLoop.run_socket_loop` | AIM-to-node socket; not read for this document                          |
| `MonitorService`      | hardware stats; low disk space notification                                 |
| `CurrencyService.update_oracle_loop` | fetches `USD-HyPC` and `USDC-HyPC` from CoinMarketCap every `currency_update_rate` (30 min) |
| `RoyaltyLoop`         | sends accumulated royalties on chain above `royalty_threshold`              |
| `UpgradeService`      | checks the release bucket                                                   |
| `UniswapLoop`         | swaps HyPC for ETH when gas is low                                          |
| `HealthService`       | health checks                                                               |
| `HyperVMLoop`         | sleeps                                                                      |
| `DepositsLoop`        | re-verifies pending deposits (3.5)                                          |
| `ReplicateLoop`       | copies merklizer blocks into `blocks` and `block_data` (`replication_mode`) |
| `MerkleLoop` (merkle process) | posts the node data and receipts each block (10.3)                  |

## 13. Defects found in the old code

These are what the code does, not what it meant.  A drop-in must decide
for each one whether to copy it or fix it.  The recommendation is in
section 14.

1. `POST /vm` always ends in `500 (unhandled)` (3.6).
2. `/aim/<non-number>/...` and `/aim/<empty slot>/...` end in
   `500 (unhandled)` instead of 404.
3. A `tx-protocol` other than `1` or `2` ends in `500 (unhandled)`.
4. Under the `nullpay` driver, every metered call ends in
   `500 (unhandled)` after the AIM has run and the balance was charged:
   `queue_computation_proof` reads `sender` and `protocol` from the
   driver's result, which lacks them (6.5).  Only public endpoints,
   `manifest.json` and cost queries work under `nullpay`.
5. On the admin listener, every call to an endpoint that is not
   `is_public` ends in `500 (unhandled)` after the AIM has run:
   `forward_request` builds no receipt for the admin listener, and the
   handler then reads `timestamp` from the empty object.
6. The `registered-deposit-tx` response header of `/aim` is always `""`:
   the handler tests `tx_obj["tx_id"]`, a key the parser never sets.
7. `/deposits` never returns `currency_type`: the field name in the
   projection has a trailing tab.
8. The signature error (6.4) echoes every request header in the body.
9. The signature is checked before the nonce.  A wrong nonce with a bad
   signature reports `Invalid nonce`, not the signature.
10. When the sender has no stored nonce, the `next_nonce` header of the
    `Invalid nonce` error is hashed twice: `get_nonce_message` already
    returns the hash, and the caller hashes it again.  The client
    cannot use that value; it must call `/nonce`.
11. `GET /nonce` without `sender` returns status 200 with an error body.
12. `/nonce` for a sender that has no balance document creates one.  A
    call with an empty `tx-sender` creates a document with `_id: ""`.
13. The cost query response is parsed without a guard: an AIM that
    returns anything but `{"costs": [...]}` ends the call in
    `500 (unhandled)`.
14. The node charges whatever the AIM reports in `costs`, on any status
    code.  A 500 from the AIM with a `costs` header is charged.
15. A charge that fails after the call returns 402 and discards the
    AIM's output.  The work was done and not paid.
16. The AIM's cost list and `uri_cost` rules use arbitrary units.  No
    code scales them to the balance's 10^-6 units (8.5).
17. The `pyhypercycle-aim` client sends `spend_order`; the node reads
    `tx-spend-order`.  The client's spend order is ignored.
18. The `mosaic` client leaves `tx-id` and `tx-value` out of the
    protocol-2 message; this node signs every `tx-*` header except
    `tx-signature` and `tx-signed-headers` (6.2).
19. `DockerService.get_image_id_from_name` never returns an id: its
    loop variable shadows `tag`, and `parititon` is misspelled.  The
    AIM loop fills `image_id` later from the running container.
20. `AIMProcessorService.get_vm_cost` has a prune loop that compares a
    dict to 0.  It never prunes.  No effect.
21. `PendingDepositTransaction.ensure_indexes` indexes `register_time`;
    the documents use `registered_time`.
22. The ECDSA receipt signature uses SHA-1 (10.1).

## 14. What a drop-in must keep

### 14.1 Keep byte for byte

- The nonce format of section 5, its hashing, the `/nonce` response,
  the `tx-nonce` comparison, the advance rule, and the
  `next_nonce`/`next-nonce` headers.
- The protocol-1 and protocol-2 messages of section 6, including the
  path with query, the header selection, the sort, and the `hash-body`
  line.  EIP-191 recovery and lower-case address comparison.
- The error texts of sections 5, 6.4 and 7, the status codes 400, 402,
  403, 500, and the headers of step 17, both spellings.
- The `/aim/<slot>/<path>` form, the `manifest.json` public rule, the
  `cost_only`/`cost-only` headers, and the cost-only response body.
- The AIM interface of section 8: port 4000, the two cost-query
  headers, the `costs` response header, the three forwarded headers,
  and the `aim-header-` rule.
- The receipt of section 10: `input_msg`, `output_msg`,
  `compute_message`, `compute_hash`, the ECDSA-SHA-1 signature and the
  128-hex public key, the stored proof, and the merklizer post.
- `signing.pem` and both keys derived from it (10.4).
- The `/info` keys that clients read: `address`, `node_id`, `tm`
  (`driver`, `address`), `aim.aims[].slot`, `aim.aims[].image_name`,
  `status: "alive"`, `network`, `license`, `protocol_version`.
- `/balance` request headers and response keys; `/nodes` both methods;
  `/exchange_rates`; the CORS headers and the OPTIONS catch-all.

### 14.2 May change

- Defects 1 to 13 above should be fixed by answering a proper status
  and a short text body on the same path.  A client never depended on
  a traceback.
- Defects 14 and 15: keep the behaviour (charge what the AIM reports;
  402 when the balance does not cover it), and keep the AIM's output
  out of the 402 response, as the old node does.
- Admin routes may answer `{"error": "not configured"}` where the
  feature is not built (step 5).
- The license freelancing routes (3.8) may answer `not configured`.
- `POST /vm` is new (step 4) and gets its own section in this file,
  marked as new.

### 14.3 Open decisions

Taken; section 16 says how.  The reasoning stays here.

1. **The receipt signature uses SHA-1.**  Byte-for-byte compatibility
   says keep it.  Nothing verifies these signatures in the code we
   have; the merklizer does, and its code is not available.  Keep
   SHA-1 for the old receipt; the `/vm` receipt (step 4) can use
   SHA-256.
2. **`tx-id` and `tx-value` in the protocol-2 message.**  The 2026
   client excludes them; the old node includes them.  A drop-in can
   accept both: verify with the old rule, and on failure retry with
   `tx-id` and `tx-value` removed.  This is cheap and serves both
   clients.  To be decided.
3. **Units.**  Keep the old behaviour (no scaling).  The reference AIM
   of step 2 reports costs in units of 10^-6 HyPC.
4. **`spend_order` versus `tx-spend-order`.**  Read both.
5. **The nullpay driver.**  The new `null` driver (step 6) must return
   `sender` and `protocol` from signature verification, so that
   receipts work without a chain.  It must also decide whether to check
   nonces.  Recommendation: check nonces and signatures exactly as the
   ethereum driver does, and only skip the chain.  Then a test run with
   the null driver exercises the whole contract.

## 15. `/vm`: code the requester sends (new)

This section is new.  Nothing in the old node did this; the old `/vm`
never worked (3.6).  The route runs a program through hypervm (its
client module, `manager/hypervm_client.py`; its wire format is
hypervm's PROTOCOL.md) and signs a receipt over the result.

### 15.1 The request

```
POST /vm
tx-* headers as for /aim (sections 4, 5, 6); the signed URI is "/vm"
body: {"vm": "python", "code": "<source>", "stdin": "<text>", "name": "code.py"}
```

`code` is required.  `stdin` defaults to `""`, `vm` to the node's
configured VM, `name` to `code.py` (letters, digits, `.`, `_`, `-`).
A `cost_only` header makes it a cost query.  Only POST.

### 15.2 The steps

1. The body must be a JSON object with a string `code`, else 400.
2. The transaction headers are parsed (section 4); the signature is
   checked (sections 5, 6).
3. `cost_only`: 200 with the estimate, `{"HyPC": {"min": per_call,
   "max": per_call + per_second * timeout, "estimated_cost": per_call}}`,
   as JSON; nothing runs.
4. Signature error: 400 with the error text (6.4).  Mainnet without a
   license: 500 as in 7 step 9.
5. The sender's total balance (7 step 12) must cover `min`, else 402
   `Insufficient balance.`.
6. The code runs: `HyperVM(address, vm).run(code, stdin, name,
   hypercycle={"sender", "node", "nonce", "driver", "vm"})`.  The
   `hypercycle` header is the envelope the program may read
   (hypervm's PROTOCOL.md).  hypervm's limits apply (its README, "Run a
   node").
   If hypervm refuses the request (a missing VM, a bad name): 502,
   text `VM refused the request: <status line>`, nothing charged.  If
   hypervm cannot be reached: 503, `VM not reachable: <reason>`.
7. The price is `per_call + per_second * ceil(seconds)` in units of
   10^-6 HyPC, from `config.hypervm.price`.  It is charged as in
   section 9; if the balance no longer covers it: 402, the output is
   discarded.
8. The receipt (15.3) is built, signed, stored, and returned.

### 15.3 The response

Status 200, `Content-Type: application/json`, the headers of 7 step 17
(`value_used` = `{"HyPC": {"used": <price>}}`), and the body:

```json
{"exit": 0, "signal": 0, "timed_out": false, "cpu_limit": false,
 "stdout": "...", "stderr": "...", "truncated": false, "seconds": 0.21,
 "receipt": { ...15.4... }}
```

The first seven fields are hypervm's `Result` (its PROTOCOL.md).  200 means
the program ran; read `exit`, `signal`, `timed_out` and `cpu_limit` for
how it went.  A failed program is charged like a successful one.

### 15.4 The receipt

```json
{
  "version": 1,
  "kind": "vm",
  "node": "<node_address>",
  "worker": "<node public key, 128 hex, as in 10.4>",
  "sender": "<tx-sender>",
  "nonce": "<tx-nonce>",
  "vm": "python",
  "code_hash": "<sha256 of the code, UTF-8>",   "code_length": <bytes>,
  "stdin_hash": "<sha256 of stdin>",            "stdin_length": <bytes>,
  "started": <unix time>, "finished": <unix time>,
  "result": {"exit", "signal", "timed_out", "cpu_limit", "truncated",
             "stdout_hash", "stdout_length", "stderr_hash", "stderr_length"},
  "value_used": {"HyPC": {"used": <price>}},
  "input_signature": {"message": "<the message the client signed>",
                      "signature": "<tx-signature>", "protocol_version": "1"|"2"},
  "_id": "<sha256 of the canonical JSON of everything above>",
  "signature": "<ECDSA secp256k1, SHA-256, deterministic (RFC 6979), r||s, 128 hex>"
}
```

The signed data is `_id` as ASCII bytes.  Unlike the old receipt
(10.1) the hash is SHA-256 and the signature is deterministic: the same
run, signed twice, gives the same bytes.  Bodies are not in the receipt;
their hashes and lengths are, so a requester who kept the code, the
stdin and the output can prove what ran and what came out.

To verify: remove `_id` and `signature`; `_id` must equal the SHA-256
of the canonical JSON (keys sorted, no spaces, UTF-8) of the rest;
verify `signature` over the ASCII of `_id` with `worker` as an
uncompressed secp256k1 point and SHA-256.  `manager/receipts.py:verify_vm`
does this.

Receipts are stored in the node's `computations` table with the old
ones (10.3), `kind: "vm"`, and are not posted to a merklizer; the
merklizer format is the old one.  The admin route `GET /receipts` lists
them.

## 16. What this node does differently

`manager/` is the drop-in.  It keeps everything in 14.1.  These are the
differences, each by choice:

1. Defects 1 to 13 of section 13 answer a status and a line of text:
   `/vm` works (15); a bad or empty slot is 404 `No such AIM slot.`;
   an unknown `tx-protocol` is 400; the null driver's receipts work
   (13.4); admin-port calls to non-public endpoints answer and record
   nothing (13.5); `/deposits` returns `currency_type`; the signature
   error omits the request headers; `next_nonce` for a sender without
   a nonce is hashed once; an AIM that refuses a cost query with a
   non-2xx status has that answer passed to the client (13.13).
2. Defects 14 to 16 are kept as they were: the AIM's `costs` are
   charged on any status; a failed charge after the call is 402 with
   the output discarded; units are not scaled.
3. `tx-spend-order` and `spend_order` are both read (13.17).
4. The protocol-2 message is checked twice when the first check fails:
   with every `tx-*` header (the old rule), then without `tx-id` and
   `tx-value` (the 2026 client's rule, 13.18).  The stored proof records
   the message that verified.
5. The null driver (`manager/drivers/null_driver.py`) checks nonces and
   signatures as the ethereum driver does and accepts deposits from a
   `tx-value` header.  The old `nullpay` checked nothing (6.5).
6. The old receipt keeps ECDSA with SHA-1 (10.1).  The new VM receipt
   uses SHA-256, deterministic (15.4).
7. One process serves both listeners; the merkle process is a loop in
   it.  SQLite replaces MongoDB; a JSON file replaces `config.yaml`;
   `setup.json` and `signing.pem` are as they were.
8. Where the old node needed a Docker registry, a merklizer or an
   upgrade bucket, the admin routes answer "not configured" in the
   shape the old UI reads (manager/README.md has the table).  AIMs are
   registered by address; the node does not start containers.
9. `GET /receipts` on the admin listener, and `POST /vm`, are new.
10. The ethereum driver is a stub that states what the real one must
    check (DRIVERS.md); signatures and the hot wallet address work
    without it.
