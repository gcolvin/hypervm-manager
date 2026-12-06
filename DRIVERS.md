# Payment drivers

A payment driver is the part of the node that knows a chain.  The node
does the rest: it reads the transaction headers, checks nonces and
signatures, keeps balances, charges for calls, books royalties and
writes receipts (COMPAT.md 4, 5, 6, 9, 10).  A driver answers four
questions:

1. Where do deposits go, and what does `/info` say about payments?
2. Is this deposit real, and how much is it?
3. Did this sender sign this message?
4. How does the node itself sign a message?

This file is enough to write one.  `manager/drivers/null_driver.py` is
the smallest example; `manager/drivers/ethereum.py` is the shape of the
real one, with the chain checks written out as a comment.

## Where a driver lives

A driver is a class in `manager/drivers/<name>.py` that subclasses
`manager.drivers.Driver`.  `manager/drivers/__init__.py:load()` maps the
configured name to the class:

```json
"payment_engine": {"driver": "null", "address": "null"}
```

Add a line to `load()` for a new name.  `Driver.__init__(config, keys,
db)` stores the three objects a driver may need: the configuration, the
node's keys (`manager/keys.py`), and the database (`manager/db.py`).

## The four methods

### `address() -> str`

Where a client sends tokens.  It appears as `tm.address` in `/info`,
and clients read it to make a deposit (COMPAT.md 3.1).  For an
Ethereum-style driver the hot wallet derives from `signing.pem`:
`self.keys.hotwallet_address()` (COMPAT.md 10.4).

### `verify_deposit(tx, txid) -> (ok, message, value, origin)`

`tx` is the parsed transaction (below); `txid` is the `tx-id` header,
or `""` when the client sent none.  Check the deposit on the chain and
return:

- `ok`: `True` when the deposit is real and final.
- `message`: a short text.  On failure it is returned to the client as
  `"Verification failed: " + message` (COMPAT.md 3.5 lists the old
  driver's messages; reuse them where they fit).
- `value`: the amount in the smallest unit of `tx["currency_type"]`
  (1 HyPC = 1,000,000).  The node credits it when `ok` and `value > 0`.
- `origin`: the account to credit.  The old node credited `tx-origin`,
  not `tx-sender`; return `tx["origin"]` to keep that.

The node calls this only when `txid` has not already been credited.
A driver that has no ids (the null driver) returns `ok` from the
headers alone; the node then makes up an id.

What the old Ethereum driver checked, in order: the transaction exists;
its receipt has status 1; its block is younger than `config.grace_period`;
`to` is the token contract of `currency_type` on this network; `from` is
`tx["origin"]`; the call data is `transfer(address,uint256)` (selector
`a9059cbb`) to `address()`; the `uint256` is the value.

### `verify_signature(sender, message, signature) -> bool`

Did `sender` sign `message`?  The default is EIP-191 personal-sign
recovery with the address compared lower-cased (COMPAT.md 6.3), which
every public client uses.  Override only for a chain with another
signature scheme; the message is then still the text of COMPAT.md 6.1
or 6.2.

### `sign(message) -> str`

The node signs a text message as itself.  The default signs EIP-191
with the hot wallet of `signing.pem` and returns hex without `0x`.
It is used for the passive receipt's `input_signature` (COMPAT.md 10.2).

## What a driver may also override

- `name`: the driver's name, as in `/info` and the receipts.
- `version`: shown in `/info` as `tm.version`.
- `native_symbol()`: the chain's own currency, for the admin balances
  page (`"HyPC"` by default).
- `info()`: the whole `tm` block of `/info`.  The default is
  `{"driver", "network", "version", "address"}`.
- `verify_request(db, tx, method, uri, body)`: return a result dict to
  replace the node's nonce-and-signature check entirely, or `None` to
  use it.  The old `nullpay` driver replaced it and broke receipts
  (COMPAT.md 13.4); the null driver here does not.  Do not override this
  unless the chain cannot use nonces at all.
- `pay_royalties(pending)`: send accumulated royalties on chain.  The
  default sends nothing.  `pending` is the rows of the `royalties`
  table; return the rows paid.

## The parsed transaction

`Driver.parse()` turns the request headers into `tx`, the same for every
driver (COMPAT.md 4):

| Key             | From header                              | Default |
|-----------------|------------------------------------------|---------|
| `sender`        | `tx-sender`                              | `""`    |
| `origin`        | `tx-origin`, else `tx-sender`            | `""`    |
| `program`       | `tx-hypc-program`                        | `""`    |
| `protocol`      | `tx-protocol`                            | `"1"`   |
| `currency_type` | `currency-type`, else `currency_type`    | `""`    |
| `nonce`         | `tx-nonce`                               | `""`    |
| `signature`     | `tx-signature`                           | `""`    |
| `driver`        | `tx-driver`; must be present             | `""`    |
| `value`         | set by the node after `verify_deposit`   | `0`     |
| `spend_order`   | `tx-spend-order`, else `spend_order`     | `[]`    |
| `raw_headers`   | every header, lower-case names, in order |         |

A driver that needs more from the headers overrides `deposit()` (see the
null driver, which reads `tx-value`), calls `super().deposit()`, and
reads its extra keys back in `verify_deposit()`.

## Testing a driver

The null driver is exercised by `manager/tests/test_compat.py`
(sections 3.5 and 5 to 10).  A chain driver needs a test chain; keep its
`verify_deposit` small enough to test with a recorded transaction.
