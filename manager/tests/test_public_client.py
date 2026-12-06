"""
The real client: hypercycle-development/pyhypercycle-aim, unmodified,
against this node.  Runs when HYPERCYCLE_CLIENT names a copy of its
hypercycle_client.py and web3 is installed; skipped otherwise.

    HYPERCYCLE_CLIENT=/path/to/hypercycle_client.py python3 -m unittest manager.tests.test_public_client
"""
import contextlib
import importlib.util
import io
import json
import os
import unittest
import urllib.request

from manager.tests.harness import Stack

PATH = os.environ.get("HYPERCYCLE_CLIENT")


def load():
    spec = importlib.util.spec_from_file_location("hypercycle_client", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(PATH and os.path.exists(PATH), "set HYPERCYCLE_CLIENT to pyhypercycle-aim's hypercycle_client.py")
class PublicClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.hc = load()
        except ImportError as e:                      # web3, requests, websocket
            raise unittest.SkipTest(str(e))
        cls.stack = Stack()
        cls.node = "127.0.0.1:%d" % cls.stack.public.port
        from eth_account import Account
        cls.account = Account.create()
        cls.pk = cls.account.key.hex()
        req = urllib.request.Request("http://" + cls.node + "/balance", data=b"", method="POST",
                                     headers={"tx-sender": cls.account.address, "tx-origin": cls.account.address,
                                              "currency-type": "HyPC", "tx-driver": "null", "tx-value": "500"})
        urllib.request.urlopen(req).read()

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def call(self, *args, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.hc.HyperCycleClient.call(self.node, self.pk, *args, **kw)

    def test_balance_and_manifest(self):
        bal = self.hc.HyperCycleClient.get_balance(self.node, address=self.account.address, driver="null")
        self.assertEqual(bal["balance"][self.account.address], {"HyPC": 500})
        m = json.loads(self.hc.HyperCycleClient.get_manifest(self.node, 0))
        self.assertEqual([e["uri"] for e in m["endpoints"]], ["/add", "/echo", "/time", "/whoami"])

    def test_protocol_2_post_and_get(self):
        self.assertEqual(json.loads(self.call(0, "post", "/add", {}, body={"a": 20, "b": 22}, driver="null")),
                         {"sum": 42})
        self.assertEqual(json.loads(self.call(0, "get", "/whoami", {}, driver="null"))["user"],
                         self.account.address)

    def test_protocol_1(self):
        res = self.call(0, "get", "/whoami", {}, protocol_version="1", driver="null")
        self.assertEqual(json.loads(res)["user"], self.account.address)

    def test_cost_only_and_public(self):
        res = self.call(0, "post", "/add", {}, body={"a": 1, "b": 2}, driver="null", cost_only=True)
        self.assertEqual(json.loads(res), {"HyPC": {"min": 2, "max": 2, "estimated_cost": 2}})
        self.assertIn("time", json.loads(self.call(0, "get", "/time", {}, driver="null", is_public=True)))
