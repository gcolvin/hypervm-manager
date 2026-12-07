"""
Test harness: the reference AIM and the node manager, in-process, on
ephemeral ports, with a fresh state directory; and a client that signs
the way the real clients do (pyhypercycle-aim, hypc-js, mosaic).

Run the tests from the repository root:

    python3 -m unittest discover -s manager/tests -t .

The /vm tests need hypervm built; they look for its programs in
HYPERVM_DIR, or in the build directory of a checkout beside this
repository (../hypervm/build).
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
HYPERVM_DIR = os.environ.get("HYPERVM_DIR") or os.path.join(os.path.dirname(ROOT), "hypervm", "build")

from aim import reference_aim                      # noqa: E402
from manager import admin, server                   # noqa: E402
from manager.config import Config                   # noqa: E402
from manager.node import Node                       # noqa: E402
from manager.web import Server                      # noqa: E402

try:
    from eth_account import Account
    from eth_account.messages import encode_defunct
except ImportError:                                 # pragma: no cover
    Account = None


class Stack:
    """One AIM, one node, two listeners."""

    def __init__(self, config_overrides=None, labels=None, uri_cost=None):
        self.tmp = tempfile.mkdtemp(prefix="hypervm-manager-test-")
        self.aim_httpd = ThreadingHTTPServer(("127.0.0.1", 0), reference_aim.Handler)
        self.aim_httpd.daemon_threads = True
        self.aim_port = self.aim_httpd.server_address[1]
        threading.Thread(target=self.aim_httpd.serve_forever, daemon=True).start()
        overrides = {
            "config_dir": self.tmp,
            "node_address": "localhost:18000",
            "aims": {"0": {"address": "127.0.0.1:%d" % self.aim_port,
                           "image_name": "reference-aim", "image_tag": "0.1",
                           "labels": labels or {}, "uri_cost": uri_cost or {}},
                     "1": {"address": "127.0.0.1:1",       # nothing listens here
                           "image_name": "dead-aim", "image_tag": "0"}},
            "currency_exchange": {"USD-HyPC": {"type": "fixed", "rate": 1.0},
                                  "USDC-HyPC": {"type": "fixed", "rate": 2.0}},
        }
        overrides.update(config_overrides or {})
        self.config = Config(os.path.join(self.tmp, "config.json"), overrides)
        self.config.save()
        self.logs = []
        self.node = Node(self.config, log=self.logs.append, echo=False)
        self.public = Server("127.0.0.1", 0, server.build(self.node), "public", self.logs.append).start()
        self.admin = Server("127.0.0.1", 0, admin.build(self.node), "admin", self.logs.append).start()
        self.url = "http://127.0.0.1:%d" % self.public.port
        self.admin_url = "http://127.0.0.1:%d" % self.admin.port

    def close(self):
        self.public.stop()
        self.admin.stop()
        self.aim_httpd.shutdown()
        self.aim_httpd.server_close()
        if self.node.loops:
            self.node.loops.stop()
        self.node.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


def http(url, method="GET", body=None, headers=None):
    """(status, headers, body bytes).  headers: a dict with the names as
    received (an http.client.HTTPMessage), so lookups are case-insensitive."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        r = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.headers, r.read()


class Client:
    """A client of the node, signing as the public clients do."""

    SIGNED = [re.compile(p) for p in (r"^tx-", r"^currency-type$", r"^cost_only$",
                                      r"^cost-only$", r"^ispublic$", r"^aim-header-")]

    def __init__(self, stack, driver="null", currency="HyPC", key=None):
        self.stack = stack
        self.url = stack.url
        self.driver = driver
        self.currency = currency
        self.account = Account.from_key(key) if key else Account.create()
        self.sender = self.account.address

    # ---- plain requests ----------------------------------------------------------

    def get(self, path, headers=None):
        return http(self.url + path, "GET", None, headers)

    def post(self, path, body=b"", headers=None):
        return http(self.url + path, "POST", body, headers)

    def base_headers(self):
        return {"tx-sender": self.sender, "tx-origin": self.sender, "tx-driver": self.driver,
                "currency-type": self.currency, "hypc-program": ""}

    def nonce(self):
        s, h, b = self.get("/nonce", {"sender": self.sender})
        return json.loads(b)["nonce"]

    def deposit(self, value, txid=None, origin=None):
        h = self.base_headers()
        h["tx-value"] = str(value)
        if txid:
            h["tx-id"] = txid
        if origin:
            h["tx-origin"] = origin
        return self.post("/balance", b"", h)

    def balance(self):
        s, h, b = self.get("/balance", self.base_headers())
        return json.loads(b)["balance"].get(self.sender, {})

    # ---- signing -----------------------------------------------------------------

    def sign(self, message):
        return Account.sign_message(encode_defunct(text=message), self.account.key).signature.hex()

    @classmethod
    def protocol2_message(cls, headers, method, uri, body, exclude=()):
        """As pyhypercycle-aim builds it: lower-case names, sorted, with
        hash-body when there is a body."""
        m = "AIM ProtocolV2 Signature:\n%s\n%s\n" % (method.upper(), uri)
        for name in sorted(headers, key=lambda n: n.lower()):
            lc = name.lower()
            if lc in ("tx-signature", "tx-signed-headers") or lc in exclude:
                continue
            if any(p.match(lc) for p in cls.SIGNED):
                m += "%s: %s\n" % (lc, headers[name])
        if body:
            m += "hash-body: " + hashlib.sha256(body).hexdigest()
        return m

    def call(self, method, path, body=None, headers=None, protocol="2", nonce=None,
             cost_only=False, exclude=(), uri=None):
        """A signed /aim call.  path: e.g. "/aim/0/add".  Returns (status,
        headers, body)."""
        h = self.base_headers()
        h["tx-protocol"] = protocol
        h.update(headers or {})
        if cost_only:
            h["cost_only"] = "1"
            h["cost-only"] = "1"
        else:
            h["tx-nonce"] = nonce or self.nonce()
            if protocol == "1":
                h["tx-signature"] = self.sign(h["tx-nonce"])
            else:
                msg = self.protocol2_message(h, method, uri or path, body, exclude)
                h["tx-signature"] = self.sign(msg)
        return http(self.url + path, method, body, h)
