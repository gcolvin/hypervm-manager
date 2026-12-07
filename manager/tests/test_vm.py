"""
COMPAT.md section 15: /vm through hypervm.  Needs hypervm built, with
its programs in HYPERVM_DIR or in ../hypervm/build; skipped otherwise.
"""
import json
import os
import subprocess
import tempfile
import time
import unittest

from manager import receipts, vm as vm_module
from manager.keys import Keys
from manager.tests.harness import Stack, Client, http, HYPERVM_DIR

HYPERVM = os.path.join(HYPERVM_DIR, "hypervm")
VMEXEC = os.path.join(HYPERVM_DIR, "vmexec")


@unittest.skipUnless(os.path.exists(HYPERVM) and os.path.exists(VMEXEC),
                     "hypervm is not built in " + HYPERVM_DIR)
class Section15VM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hypervm-vm-test-")
        os.chmod(cls.tmp, 0o755)
        cls.sock = os.path.join(cls.tmp, "sock")
        cls.log = open(os.path.join(cls.tmp, "server.log"), "w")
        cls.server = subprocess.Popen(
            [HYPERVM, "-n", "4", cls.sock, VMEXEC, "-t", "2", "-c", "2", "-m", "256", "-p", "8",
             "-r", "2", HYPERVM_DIR, os.path.join(cls.tmp, "code")],
            stdout=cls.log, stderr=subprocess.STDOUT)
        for _ in range(50):
            if os.path.exists(cls.sock):
                break
            time.sleep(0.1)
        cls.stack = Stack({"hypervm": {"address": cls.sock, "vm": "python", "timeout": 10,
                                       "price": {"per_call": 3, "per_second": 2}}})
        vm_module.attach(cls.stack.node)
        assert cls.stack.node.vm is not None

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()
        cls.server.terminate()
        cls.server.wait()
        cls.log.close()

    def funded(self, units=1000):
        c = Client(self.stack)
        c.deposit(units)
        return c

    @staticmethod
    def body(code, stdin="", **extra):
        d = {"vm": "python", "code": code, "stdin": stdin}
        d.update(extra)
        return json.dumps(d).encode()

    def test_cost_only(self):
        c = Client(self.stack)
        s, h, b = c.call("POST", "/vm", self.body("print(1)"), cost_only=True)
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), {"HyPC": {"min": 3, "max": 23, "estimated_cost": 3}})
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}})

    def test_unsigned_and_unfunded(self):
        s, h, b = http(self.stack.url + "/vm", "POST", self.body("print(1)"),
                       {"tx-driver": "null", "tx-sender": "0xabc"})
        self.assertEqual(s, 400)
        self.assertTrue(b.decode().startswith("Invalid nonce"))
        c = Client(self.stack)
        s, h, b = c.call("POST", "/vm", self.body("print(1)"))
        self.assertEqual(s, 402)
        self.assertEqual(b, b"Insufficient balance.")

    def test_bad_bodies(self):
        c = self.funded()
        for body in (b"[]", b"{}", b'{"code": 5}', b'{"code": "x", "stdin": 1}',
                     b'{"code": "x", "name": "../x"}'):
            s, h, b = c.call("POST", "/vm", body)
            self.assertEqual(s, 400, body)

    def test_run_with_stdin_and_receipt(self):
        c = self.funded(100)
        code = "import sys\nprint(sys.stdin.read().upper())"
        s, h, b = c.call("POST", "/vm", self.body(code, "hello\n"))
        self.assertEqual(s, 200, b)
        d = json.loads(b)
        self.assertEqual((d["exit"], d["signal"], d["timed_out"], d["cpu_limit"]), (0, 0, False, False))
        self.assertEqual(d["stdout"], "HELLO\n\n")
        self.assertEqual(d["stderr"], "")
        self.assertIs(d["truncated"], False)
        used = json.loads(h["value_used"])["HyPC"]["used"]
        self.assertGreaterEqual(used, 5)                        # 3 + 2 * ceil(seconds >= 1)
        self.assertEqual(c.balance(), {"HyPC": 100 - used})
        r = d["receipt"]
        self.assertEqual((r["version"], r["kind"], r["node"]), (1, "vm", "localhost:18000"))
        self.assertEqual(r["worker"], self.stack.node.keys.public_hex)
        self.assertEqual(r["sender"], c.sender)
        self.assertEqual(r["vm"], "python")
        self.assertEqual(r["code_hash"], receipts.sha256(code))
        self.assertEqual(r["stdin_hash"], receipts.sha256("hello\n"))
        self.assertEqual(r["result"]["stdout_hash"], receipts.sha256("HELLO\n\n"))
        self.assertEqual(r["result"]["exit"], 0)
        self.assertEqual(r["value_used"], {"HyPC": {"used": used}})
        self.assertEqual(r["input_signature"]["protocol_version"], "2")
        self.assertTrue(r["input_signature"]["message"].startswith("AIM ProtocolV2 Signature:\nPOST\n/vm\n"))
        self.assertTrue(receipts.verify_vm(r, Keys))
        bad = dict(r); bad["result"] = dict(r["result"], exit=1)
        self.assertFalse(receipts.verify_vm(bad, Keys))
        stored = self.stack.node.db.computation(r["_id"])
        self.assertEqual(stored["signature"], r["signature"])
        self.assertEqual(h["next_nonce"], c.nonce())

    def test_signature_is_deterministic(self):
        k = self.stack.node.keys
        self.assertEqual(k.sign(b"abc"), k.sign(b"abc"))
        self.assertTrue(Keys.verify(k.public_hex, k.sign(b"abc"), b"abc"))
        self.assertFalse(Keys.verify(k.public_hex, k.sign(b"abc"), b"abd"))

    def test_failure_is_charged_and_recorded(self):
        c = self.funded(100)
        s, h, b = c.call("POST", "/vm", self.body("import sys\nsys.exit(3)"))
        d = json.loads(b)
        self.assertEqual(s, 200)
        self.assertEqual(d["exit"], 3)
        self.assertGreaterEqual(json.loads(h["value_used"])["HyPC"]["used"], 3)
        s, h, b = c.call("POST", "/vm", self.body("1/0"))
        d = json.loads(b)
        self.assertEqual(d["exit"], 1)
        self.assertIn("ZeroDivisionError", d["stderr"])
        self.assertEqual(d["receipt"]["result"]["exit"], 1)

    def test_timeout(self):
        c = self.funded(100)
        s, h, b = c.call("POST", "/vm", self.body("import time\ntime.sleep(30)"))
        d = json.loads(b)
        self.assertEqual(s, 200)
        self.assertIs(d["timed_out"], True)
        self.assertEqual(d["signal"], 9)
        self.assertTrue(d["receipt"]["result"]["timed_out"])

    def test_unknown_vm(self):
        c = self.funded(100)
        s, h, b = c.call("POST", "/vm", self.body("x", vm="nosuch"))
        self.assertEqual(s, 502)
        self.assertIn("404", b.decode())
        self.assertEqual(c.balance(), {"HyPC": 100})

    def test_vm_down(self):
        stack = Stack({"hypervm": {"address": os.path.join(self.tmp, "nowhere"), "vm": "python"}})
        try:
            vm_module.attach(stack.node)
            c = Client(stack)
            c.deposit(100)
            s, h, b = c.call("POST", "/vm", self.body("print(1)"))
            self.assertEqual(s, 503)
            self.assertTrue(b.decode().startswith("VM not reachable"))
            self.assertEqual(c.balance(), {"HyPC": 100})
        finally:
            stack.close()
