"""
Payment drivers.  DRIVERS.md says how to write one.

A driver answers four questions the node cannot answer alone:

  1. Where do deposits go, and what does /info say about payments?   info(), address()
  2. Is this deposit real?                                            verify_deposit()
  3. Did this sender sign this message?                               verify_signature()
  4. How does the node itself sign?                                   sign()

Everything else about payments is the same for every driver and lives
here: reading the transaction headers (COMPAT.md 4), crediting a
verified deposit, the messages of COMPAT.md 3.5.
"""
import random
import time

from .. import auth


class Driver:
    name = "base"
    version = "0.1.0"

    def __init__(self, config, keys, db):
        self.config = config
        self.keys = keys
        self.db = db

    # ---- what a driver must provide --------------------------------------------

    def address(self):
        """Where a client sends tokens for this node."""
        return self.config["payment_engine"].get("address") or ""

    def native_symbol(self):
        return "HyPC"

    def info(self):
        """The `tm` block of /info (COMPAT.md 3.1)."""
        return {"driver": self.name, "network": self.config["network"],
                "version": self.version, "address": self.address()}

    def verify_deposit(self, tx, txid):
        """Check the deposit `txid` claimed by `tx`.
        Returns (ok, message, value, origin): ok True with value > 0 credits
        `origin` with `value` units of tx["currency_type"]."""
        raise NotImplementedError

    def verify_signature(self, sender, message, signature):
        """Did `sender` sign `message`?  Default: EIP-191 personal sign."""
        return auth.verify_eip191(sender, message, signature)

    def verify_request(self, db, tx, method, uri, body):
        """Return None to use the node's nonce-and-signature check
        (COMPAT.md 5, 6).  Return a result dict to replace it."""
        return None

    def sign(self, message):
        """The node signs a text message as the hot wallet, EIP-191 style.
        Returns hex without 0x, or "" when it cannot."""
        try:
            from eth_account import Account
            from eth_account.messages import encode_defunct
            signed = Account.sign_message(encode_defunct(text=message),
                                          bytes.fromhex(self.keys.hotwallet_private_key()))
            return signed.signature.hex().replace("0x", "")
        except Exception:
            return ""

    def pay_royalties(self, pending):
        """Send accumulated royalties on chain.  pending: rows of the
        royalties table.  Returns the rows paid.  Default: none."""
        return []

    # ---- shared: the transaction headers (COMPAT.md 4) -------------------------

    def parse(self, headers, header_list, cost_only=False):
        """headers: lower-case name -> first value.  Returns
        (verified, message, txid, tx) as the old parse_transaction did."""
        tx = {
            "sender": headers.get("tx-sender", ""),
            "origin": headers.get("tx-origin", "") or headers.get("tx-sender", ""),
            "program": headers.get("tx-hypc-program", ""),
            "protocol": headers.get("tx-protocol", "1"),
            "currency_type": headers.get("currency-type", "") or headers.get("currency_type", ""),
            "nonce": headers.get("tx-nonce", ""),
            "signature": headers.get("tx-signature", ""),
            "driver": headers.get("tx-driver", ""),
            "value": 0,
            "spend_order": [c.strip() for c in headers.get("tx-spend-order", "").split(",")
                            if c.strip()]
                           or [c.strip() for c in headers.get("spend_order", "").split(",")
                               if c.strip()],
            "raw_headers": list(header_list),
        }
        txid = headers.get("tx-id", "")
        if not tx["driver"]:
            return "false", "Missing driver (tx_driver)", txid, tx
        if cost_only:
            tx["cost_only"] = "1"
            return "false", "cost_only", txid, tx
        return self.deposit(tx, txid, headers)

    def deposit(self, tx, txid, headers):
        """A deposit claim (COMPAT.md 3.5).  Credits tx-origin."""
        if tx["currency_type"] not in self.config["accepting_currencies"]:
            return "false", "Node not accepting '" + tx["currency_type"] + "'", txid, tx
        if txid:
            existing = self.db.transaction(txid)
            if existing and existing.get("processed"):
                return "false", "Already processed", txid, tx
        ok, message, value, origin = self.verify_deposit(tx, txid)
        if ok and value:
            tx["value"] = value
            if not txid:                         # a driver without ids (null): make one up
                txid = "np:" + str(random.random())
            self.db.record_transaction(txid, tx, True, "Valid", "valid")
            self.db.increase(origin or tx["origin"], tx["currency_type"], value)
            return "true", "Processed: Valid Payment", txid, tx
        if txid:                                 # an ordinary call carries no tx-id: nothing to record
            self.db.record_transaction(txid, tx, False, message, "invalid")
        return "false", "Verification failed: " + message, txid, tx


def load(config, keys, db):
    name = (config["payment_engine"].get("driver") or "null").lower()
    if name in ("null", "nullpay"):
        from .null_driver import NullDriver
        return NullDriver(config, keys, db)
    if name == "ethereum":
        from .ethereum import EthereumDriver
        return EthereumDriver(config, keys, db)
    raise ValueError("unknown payment driver: " + name)
