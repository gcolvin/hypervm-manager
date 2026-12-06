"""
/vm: run code the requester sends, through hypervm, with a receipt.
COMPAT.md section 15 is the contract; this file is where it is kept.
hypervm_client.py (a copy of hypervm's client/hypervm.py) does the talking.

    POST /vm
    tx-* headers as for /aim (COMPAT.md 4, 5, 6); the signed URI is "/vm"
    body: {"vm": "python", "code": "...", "stdin": "...", "name": "code.py"}

The node checks the signature and the balance, hands the code to hypervm
through the client module, charges for the run, signs a receipt over the
Result, stores it, and returns it with the Result.
"""
import json
import math
import time

from . import auth, balances, receipts
from .hypervm_client import HyperVM, HyperVMError
from .web import Response, text


def parse_address(a):
    if isinstance(a, (list, tuple)):
        return (a[0], int(a[1]))
    a = str(a)
    if ":" in a and not a.startswith("/"):
        host, _, port = a.rpartition(":")
        return (host, int(port))
    return a


class VM:
    def __init__(self, node):
        self.node = node
        self.config = node.config["hypervm"]
        self.HyperVM, self.HyperVMError = HyperVM, HyperVMError
        self.address = parse_address(self.config["address"])
        self.timeout = float(self.config.get("timeout", 60))
        price = self.config.get("price") or {}
        self.per_call = int(price.get("per_call", 0))
        self.per_second = int(price.get("per_second", 0))

    def client(self, vm):
        return self.HyperVM(self.address, vm=vm, timeout=self.timeout)

    def estimate(self):
        return {"HyPC": {"min": self.per_call,
                         "max": self.per_call + self.per_second * int(math.ceil(self.timeout)),
                         "estimated_cost": self.per_call}}

    def price(self, seconds):
        return self.per_call + self.per_second * int(math.ceil(seconds))

    def reachable(self):
        """True when something answers at the configured address."""
        import socket
        family = socket.AF_UNIX if isinstance(self.address, str) else socket.AF_INET
        s = socket.socket(family, socket.SOCK_STREAM)
        try:
            s.settimeout(2)
            s.connect(self.address)
            return True
        except OSError:
            return False
        finally:
            s.close()

    # ---- the call ----------------------------------------------------------------

    def call(self, req):
        node = self.node

        # 1. body
        try:
            doc = json.loads(req.body)
            if not isinstance(doc, dict):
                raise ValueError("not an object")
        except ValueError as e:
            return text("Invalid request JSON body: " + str(e), 400)
        code = doc.get("code")
        if not isinstance(code, str):
            return text("Body needs \"code\": a string.", 400)
        stdin = doc.get("stdin", "")
        if not isinstance(stdin, str):
            return text("\"stdin\" must be a string.", 400)
        vm_name = str(doc.get("vm") or self.config.get("vm") or "python")
        name = str(doc.get("name") or "code.py")
        if not all(ch.isalnum() or ch in "._-" for ch in name) or ".." in name:
            return text("\"name\" may use letters, digits, '.', '_' and '-'.", 400)

        # 2. headers, 3. balance, 4. signature
        cost_only = bool(req.headers.get("cost_only") or req.headers.get("cost-only"))
        verified, message, txid, tx = node.parse(req, cost_only)
        balance = node.db.balance(tx["sender"])
        sv = auth.verify(node.db, node.driver, tx, req.method, req.path_with_query, req.body)
        nn = {"next_nonce": sv.get("next_nonce", ""), "next-nonce": sv.get("next_nonce", "")}

        # 5. cost-only answer
        estimate = self.estimate()
        zero = {"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}}
        if cost_only:
            return node.finish(json.dumps(estimate), 200, {"Content-Type": "application/json"},
                               zero, verified, message, tx, sv)

        # 6. signature gate; 7. license gate
        if "error" in sv:
            return text(sv["error"], 400, nn)
        if node.config["network"] == "mainnet" and not node.setup.get("license_number"):
            return text("Node does not have an assigned license", 500, nn)

        # 8. minimum balance
        if balances.total_in_hypc(node.config, node.db, balance) < estimate["HyPC"]["min"]:
            return node.finish("Insufficient balance.", 402, {}, {"HyPC": {"used": 0}},
                               verified, message, tx, sv)

        # 9. the run
        envelope = {"sender": tx["sender"], "node": node.config["node_address"],
                    "nonce": tx["nonce"], "driver": tx["driver"], "vm": vm_name}
        started = time.time()
        try:
            result = self.client(vm_name).run(code, stdin, name=name, hypercycle=envelope)
        except self.HyperVMError as e:
            return node.finish("VM refused the request: " + e.status, 502, {},
                               {"HyPC": {"used": 0}}, verified, message, tx, sv)
        except OSError as e:
            return node.finish("VM not reachable: " + str(e), 503, {},
                               {"HyPC": {"used": 0}}, verified, message, tx, sv)
        finished = time.time()

        # 10. cost used, 11. charge
        value_used = {"HyPC": {"used": self.price(finished - started)}}
        paid = balances.charge(node.config, node.db, tx["sender"], value_used,
                               tx.get("spend_order", []), {}, None, node.driver.name)
        if not paid:
            return node.finish("Insufficient balance.", 402, {}, {"HyPC": {"used": 0}},
                               verified, message, tx, sv)

        # 12. the receipt
        receipt = receipts.vm_receipt(node.keys, node.config["node_address"], tx["sender"],
                                      tx["nonce"], vm_name, code, stdin, result, value_used, sv,
                                      started, finished)
        node.db.store_computation(receipt)

        # 13. the reply
        body = {"exit": result.exit, "signal": result.signal, "timed_out": result.timed_out,
                "cpu_limit": result.cpu_limit, "stdout": result.stdout, "stderr": result.stderr,
                "truncated": result.truncated, "seconds": round(finished - started, 3),
                "receipt": receipt}
        return node.finish(json.dumps(body), 200, {"Content-Type": "application/json"},
                           value_used, verified, message, tx, sv)


def attach(node):
    """Give the node a VM when hypervm is configured.  Returns it, or None."""
    try:
        vm = VM(node)
    except Exception as e:                     # no client module, bad address
        node.log("vm: not attached: " + str(e))
        return None
    node.vm = vm
    node.log("vm: hypervm at %s (%s)" % (node.config["hypervm"]["address"],
                                        "reachable" if vm.reachable() else "not answering yet"))
    return vm
