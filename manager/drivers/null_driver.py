"""
The null driver: payments without a chain.  For tests and private nodes.

A deposit is the `tx-value` header: `POST /balance` with `tx-sender`,
`tx-driver: null`, `currency-type: HyPC`, `tx-value: 1000000` credits the
sender one HyPC.  Anyone can do this, so never expose a node with this
driver to people you would charge.

Nonces and signatures are checked exactly as for the ethereum driver
(COMPAT.md 5, 6), so a client that works here works against a real node.
The old node's `nullpay` driver skipped those checks and crashed on
every metered call (COMPAT.md 13.4); this one does not.
"""
from . import Driver


class NullDriver(Driver):
    name = "null"

    def address(self):
        return self.config["payment_engine"].get("address") or "null"

    def deposit(self, tx, txid, headers):
        if not tx["currency_type"]:
            tx["currency_type"] = "HyPC"
        try:
            tx["claimed_value"] = int(headers.get("tx-value", "0") or "0")
        except ValueError:
            tx["claimed_value"] = 0
        return super().deposit(tx, txid, headers)

    def verify_deposit(self, tx, txid):
        value = tx.get("claimed_value", 0)
        if value <= 0:
            return False, "tx-value must be a positive integer", 0, tx["origin"]
        return True, "Valid", value, tx["origin"]
