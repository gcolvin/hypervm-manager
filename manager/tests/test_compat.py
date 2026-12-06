"""
COMPAT.md made executable.  Each class is a section of COMPAT.md; each
test names the rule it checks.  Where the old node had a defect that
section 14.2 says to fix, the test checks the fix and says so.
"""
import hashlib
import json
import unittest

from manager import auth, receipts
from manager.keys import Keys
from manager.tests.harness import Stack, Client, http


class Base(unittest.TestCase):
    labels = {}
    uri_cost = {}
    overrides = {}

    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(cls.overrides, labels=cls.labels, uri_cost=cls.uri_cost)

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def client(self, **kw):
        c = Client(self.stack, **kw)
        return c

    def funded(self, units=1000, **kw):
        c = self.client(**kw)
        s, h, b = c.deposit(units)
        self.assertEqual(json.loads(b)["verification_message"], "Processed: Valid Payment")
        return c


class Section2Listeners(Base):
    def test_cors_on_every_response(self):
        for path in ("/info", "/nonce", "/nope", "/aim/0/manifest.json"):
            s, h, b = http(self.stack.url + path)
            self.assertEqual(h["Access-Control-Allow-Origin"], "*", path)
            self.assertEqual(h["Access-Control-Allow-Methods"], "GET, POST, OPTIONS", path)
            self.assertEqual(h["Access-Control-Allow-Headers"], "*", path)
            self.assertEqual(h["Access-Control-Allow-Credentials"], "false", path)

    def test_options_catch_all(self):
        for path in ("/aim/0/add", "/balance", "/anything/at/all"):
            s, h, b = http(self.stack.url + path, "OPTIONS")
            self.assertEqual(s, 200, path)
            self.assertEqual(b, b"")
            self.assertEqual(h["Access-Control-Max-Age"], "86400")

    def test_admin_listener_is_separate(self):
        s, h, b = http(self.stack.admin_url + "/info")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["status"], "alive")


class Section3Routes(Base):
    def test_3_1_info(self):
        s, h, b = http(self.stack.url + "/info")
        d = json.loads(b)
        self.assertEqual(d["status"], "alive")
        self.assertEqual(d["node_version"], "0.4.8")
        self.assertEqual(d["protocol_version"], "2")
        self.assertEqual(d["address"], "localhost:18000")
        self.assertEqual(d["node_id"], hashlib.sha256(b"localhost:18000").hexdigest()[:16])
        self.assertEqual(d["network"], "testnet")
        self.assertEqual(d["tm"]["driver"], "null")
        self.assertIn("address", d["tm"])
        self.assertEqual(d["vm"], {"version": "0.0.1"})
        self.assertEqual(d["aim"]["interface_version"], "0.0.1")
        a = d["aim"]["aims"][0]
        self.assertEqual((a["slot"], a["image_name"], a["image_tag"]), (0, "reference-aim", "0.1"))
        self.assertIn(a["status"], ("offline", "starting", "downloading", "running", "virtual"))
        self.assertIn(d["platform"], ("x86_64", "arm64"))
        for k in ("memory", "cpu_count", "disk_space", "disk_space_free", "gpu_count", "gpus"):
            self.assertIn(k, d["hardware"])
        self.assertIsNone(d["license"])
        self.assertEqual(d["accepting_currencies"], ["HyPC", "USDC"])
        self.assertIn("license_freelancing", d)
        self.assertIs(d["license_freelancing_active"], False)
        self.assertNotIn("environment", json.dumps(d["aim"]))

    def test_3_2_exchange_rates(self):
        s, h, b = http(self.stack.url + "/exchange_rates")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), [])

    def test_3_3_nonce_without_sender(self):
        s, h, b = http(self.stack.url + "/nonce")
        self.assertEqual(s, 200)                        # the old node's status; COMPAT.md 13.11
        self.assertEqual(json.loads(b), {"error": "Invalid sender header"})

    def test_3_4_deposits(self):
        s, h, b = http(self.stack.url + "/deposits")
        self.assertEqual(s, 400)
        self.assertEqual(json.loads(b), {"error": "Sender or transaction ID is required"})
        c = self.client()
        c.deposit(5, txid="np:test-3-4")
        s, h, b = http(self.stack.url + "/deposits?sender=" + c.sender)
        d = json.loads(b)
        self.assertEqual(d["total_count"], 1)
        self.assertEqual(d["data"][0]["_id"], "np:test-3-4")
        self.assertEqual(d["data"][0]["value"], 5)
        s, h, b = http(self.stack.url + "/deposits?tx_id=np:test-3-4")
        self.assertEqual(json.loads(b)["data"]["sender"], c.sender)
        s, h, b = http(self.stack.url + "/deposits?sender=" + c.sender + "&status=pending")
        self.assertEqual(json.loads(b), {"data": [], "total_count": 0})

    def test_3_5_balance_messages(self):
        c = self.client()
        s, h, b = c.get("/balance", {"tx-sender": c.sender})
        self.assertEqual(json.loads(b)["verification_message"], "Missing driver (tx_driver)")
        self.assertEqual(json.loads(b)["verified"], "false")
        s, h, b = c.get("/balance", c.base_headers())
        d = json.loads(b)
        self.assertEqual((d["verified"], d["verification_message"]), ("false", "cost_only"))
        self.assertEqual(d["balance"], {c.sender: {}})
        self.assertEqual(d["registered_deposit"], "")
        self.assertEqual(d["latest_valid_tx"], [])
        s, h, b = c.deposit(10, txid="np:test-3-5")
        d = json.loads(b)
        self.assertEqual((d["verified"], d["verification_message"]), ("true", "Processed: Valid Payment"))
        self.assertEqual(d["balance"], {c.sender: {"HyPC": 10}})
        s, h, b = c.deposit(10, txid="np:test-3-5")
        d = json.loads(b)
        self.assertEqual((d["verified"], d["verification_message"]), ("false", "Already processed"))
        self.assertEqual(d["balance"], {c.sender: {"HyPC": 10}})
        s, h, b = c.deposit(0, txid="np:test-3-5-zero")
        d = json.loads(b)
        self.assertEqual(d["verified"], "false")
        self.assertTrue(d["verification_message"].startswith("Verification failed: "))
        self.assertEqual(d["registered_deposit"], "Deposit registered: Waiting for confirmation")
        h = c.base_headers()
        h["currency-type"] = "DOGE"
        h["tx-value"] = "5"
        s, hh, b = c.post("/balance", b"", h)
        self.assertEqual(json.loads(b)["verification_message"], "Node not accepting 'DOGE'")

    def test_3_5_credit_goes_to_origin(self):
        c = self.client()
        other = Client(self.stack)
        s, h, b = c.deposit(7, origin=other.sender)
        d = json.loads(b)
        self.assertEqual(d["verified"], "true")
        self.assertEqual(d["balance"], {c.sender: {}})         # keyed by tx-sender
        self.assertEqual(other.balance(), {"HyPC": 7})         # credited to tx-origin

    def test_3_6_vm_without_hypervm(self):
        s, h, b = http(self.stack.url + "/vm", "POST", b"{}")
        self.assertEqual(s, 503)                                # new: not the old 500 traceback

    def test_3_7_nodes(self):
        s, h, b = http(self.stack.url + "/nodes", "POST", json.dumps({"address": "1.2.3.4:8000"}).encode())
        self.assertEqual(json.loads(b), {"result": None})
        s, h, b = http(self.stack.url + "/nodes")
        self.assertIn("1.2.3.4:8000", json.loads(b)["nodes"])
        s, h, b = http(self.stack.url + "/nodes?network=mainnet")
        self.assertEqual(json.loads(b), {"nodes": []})

    def test_3_8_freelancing_not_configured(self):
        for path, method in (("/message/1/0xabc/2/ethereum", "GET"),
                             ("/submit_license", "POST"), ("/remove_license", "POST")):
            s, h, b = http(self.stack.url + path, method, b"{}")
            self.assertEqual(s, 200)
            self.assertEqual(json.loads(b)["status"], "error")
        s, h, b = http(self.stack.url + "/signature")
        self.assertEqual(json.loads(b), {})


class Section5Nonce(Base):
    def test_nonce_is_a_hash_and_stable(self):
        c = self.client()
        n1, n2 = c.nonce(), c.nonce()
        self.assertEqual(n1, n2)
        self.assertRegex(n1, r"^[0-9a-f]{64}$")
        self.assertNotEqual(n1, Client(self.stack).nonce())
        stored = self.stack.node.db.get_nonce(c.sender)
        self.assertTrue(stored.startswith("HYPC_" + c.sender + "_0_"))
        self.assertEqual(auth.hn(stored), n1)

    def test_advance_on_success_and_next_nonce_header(self):
        c = self.funded()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}')
        self.assertEqual(s, 200)
        self.assertEqual(h["next_nonce"], h["next-nonce"])
        self.assertEqual(h["next_nonce"], c.nonce())
        stored = self.stack.node.db.get_nonce(c.sender)
        self.assertEqual(stored.split("_")[2], "1")

    def test_wrong_nonce(self):
        c = self.funded()
        good = c.nonce()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}', nonce="0" * 64)
        self.assertEqual(s, 400)
        self.assertEqual(b.decode(), "Invalid nonce: [" + "0" * 64 + "]")
        self.assertEqual(h["next_nonce"], good)                 # unchanged
        self.assertEqual(h["Content-Type"].split(";")[0], "text/html")

    def test_no_nonce_stored_gives_a_usable_next_nonce(self):
        """COMPAT.md 13.10: the old node hashed this value twice."""
        c = self.client()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}', nonce="1" * 64)
        self.assertEqual(s, 400)
        self.assertEqual(h["next_nonce"], c.nonce())

    def test_bad_signature_does_not_advance(self):
        c = self.funded()
        good = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": good, "tx-signature": "00" * 65})
        s, hh, b = c.post("/aim/0/add", b'{"a":1,"b":1}', h)
        self.assertEqual(s, 400)
        self.assertTrue(b.decode().startswith("Signature invalid for nonce\nexpected message: " + good))
        self.assertEqual(hh["next_nonce"], good)
        self.assertEqual(c.nonce(), good)

    def test_cost_query_with_a_valid_nonce_advances(self):
        c = self.funded()
        before = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": before, "tx-signature": c.sign(before),
                  "cost_only": "1"})
        s, hh, b = c.post("/aim/0/add", b'{"a":1,"b":1}', h)
        self.assertEqual(s, 200)
        self.assertNotEqual(c.nonce(), before)
        self.assertEqual(hh["next_nonce"], c.nonce())

    def test_sender_is_case_sensitive(self):
        c = self.funded()
        n = c.nonce()
        h = c.base_headers()
        h["tx-sender"] = c.sender.lower()
        h.update({"tx-protocol": "1", "tx-nonce": n, "tx-signature": c.sign(n)})
        s, hh, b = c.post("/aim/0/add", b'{"a":1,"b":1}', h)
        self.assertEqual(s, 400)
        self.assertTrue(b.decode().startswith("Invalid nonce"))


class Section6Signatures(Base):
    def test_protocol_1_signs_the_nonce(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/whoami", protocol="1")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["user"], c.sender)

    def test_protocol_1_accepts_0x_prefix(self):
        c = self.funded()
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": n, "tx-signature": "0x" + c.sign(n).replace("0x", "")})
        s, hh, b = c.post("/aim/0/add", b'{"a":2,"b":2}', h)
        self.assertEqual(s, 200)

    def test_protocol_2_message_matches_the_node(self):
        """The node's own expected message (from the error body) must equal
        the one the public clients build."""
        c = self.funded()
        body = b'{"a":1,"b":1}'
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "2", "tx-nonce": n, "aim-header-x-trace": "7",
                  "cost-only": "", "isPublic": "0", "tx-max-spend": "5"})
        expected = Client.protocol2_message(h, "POST", "/aim/0/add?q=1", body)
        h["tx-signature"] = "00" * 65
        s, hh, b = c.post("/aim/0/add?q=1", body, h)
        self.assertEqual(s, 400)
        got = b.decode().split("expected message: ", 1)[1].split("\nsender: ")[0]
        self.assertEqual(got, expected)
        self.assertIn("aim-header-x-trace: 7\n", got)
        self.assertIn("ispublic: 0\n", got)
        self.assertIn("tx-max-spend: 5\n", got)
        self.assertNotIn("hypc-program", got)
        self.assertTrue(got.endswith("hash-body: " + hashlib.sha256(body).hexdigest()))
        self.assertIn("\n/aim/0/add?q=1\n", got)
        self.assertNotIn("raw_headers", b.decode())           # COMPAT.md 13.8, fixed

    def test_protocol_2_get_has_no_hash_body(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/whoami", protocol="2")
        self.assertEqual(s, 200)
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "2", "tx-nonce": n, "tx-signature": "00" * 65})
        s, hh, b = c.get("/aim/0/whoami", h)
        got = b.decode().split("expected message: ", 1)[1].split("\nsender: ")[0]
        self.assertNotIn("hash-body", got)
        self.assertTrue(got.endswith("\n"))

    def test_protocol_2_signed_call_works(self):
        c = self.funded()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":40,"b":2}', protocol="2")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), {"sum": 42})

    def test_protocol_2_mosaic_form(self):
        """COMPAT.md 14.3.2: tx-id and tx-value left out of the message."""
        c = self.funded()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":2}', headers={"tx-id": "0xdead"},
                         exclude=("tx-id", "tx-value"))
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), {"sum": 3})

    def test_wrong_signer(self):
        c = self.funded()
        other = Client(self.stack)
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": n, "tx-signature": other.sign(n)})
        s, hh, b = c.post("/aim/0/add", b'{"a":1,"b":1}', h)
        self.assertEqual(s, 400)
        self.assertTrue(b.decode().startswith("Signature invalid"))

    def test_unsupported_protocol(self):
        c = self.funded()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}', protocol="3")
        self.assertEqual(s, 400)                                # COMPAT.md 13.3, fixed
        self.assertIn("tx-protocol", b.decode())


class Section7AimCall(Base):
    def test_step_1_bad_json(self):
        s, h, b = http(self.stack.url + "/aim/0/add", "POST", b"not json")
        self.assertEqual(s, 400)
        self.assertTrue(b.decode().startswith("Invalid request JSON body: "))

    def test_step_5_bad_slot(self):
        for path in ("/aim/x/add", "/aim/9/add", "/aim//add"):
            s, h, b = http(self.stack.url + path)
            self.assertEqual(s, 404, path)                     # COMPAT.md 13.2, fixed
            self.assertEqual(b, b"No such AIM slot.")

    def test_step_6_aim_down(self):
        s, h, b = http(self.stack.url + "/aim/1/manifest.json")
        self.assertEqual(s, 500)
        self.assertTrue(b.decode().startswith("AIM connection error: "))

    def test_step_6_private_endpoint(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/secret")
        self.assertEqual(s, 403)
        self.assertEqual(b, b"Endpoint is private.")
        self.assertEqual(h["next_nonce"], h["next-nonce"])

    def test_step_6_unknown_endpoint_goes_to_the_aim(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/nope")
        self.assertEqual(s, 404)                                # the AIM's answer to the cost query
        self.assertEqual(json.loads(b)["error"], "no such endpoint: /nope")   # COMPAT.md 13.13, fixed
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"used": 0}})

    def test_step_7_manifest_needs_nothing(self):
        s, h, b = http(self.stack.url + "/aim/0/manifest.json")
        self.assertEqual(s, 200)
        d = json.loads(b)
        self.assertEqual([e["uri"] for e in d["endpoints"]], ["/add", "/echo", "/time", "/whoami"])
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"used": 0}})
        self.assertEqual(h["verification_message"], "Missing driver (tx_driver)")

    def test_step_11_cost_only(self):
        c = self.client()
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}', cost_only=True)
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), {"HyPC": {"min": 2, "max": 2, "estimated_cost": 2}})
        self.assertEqual(h["Content-Type"], "application/json")
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}})
        self.assertEqual(h["verification_message"], "cost_only")
        s, h, b = c.call("POST", "/aim/0/echo", b'{"abc": 1}', cost_only=True)
        self.assertEqual(json.loads(b), {"HyPC": {"min": 10, "max": 10, "estimated_cost": 10}})

    def test_step_12_minimum_balance(self):
        c = self.client()                                       # no deposit
        s, h, b = c.call("POST", "/aim/0/add", b'{"a":1,"b":1}')
        self.assertEqual(s, 402)
        self.assertEqual(b, b"Insufficient balance.")
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"used": 0}})
        self.assertEqual(h["Content-Type"].split(";")[0], "text/plain")

    def test_step_13_to_17_metered_call(self):
        c = self.funded(100)
        body = b'{"a":2,"b":3}'
        s, h, b = c.call("POST", "/aim/0/add", body)
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b), {"sum": 5})
        self.assertEqual(h["Content-Type"], "application/json")
        for name in ("value_used", "value-used"):
            self.assertEqual(json.loads(h[name]), {"HyPC": {"used": 2}})
        for name in ("verified_input_tx", "verified-input-tx"):
            self.assertEqual(h[name], "false")
        for name in ("verification_message", "verification-message"):
            self.assertTrue(h[name].startswith("Verification failed: "))   # no tx-id: the driver's message
        self.assertEqual(h["registered-deposit-tx"], "")
        self.assertEqual(json.loads(h["latest-valid-tx"]), [])
        self.assertEqual(h["costs"], json.dumps([{"currency": "HyPC", "used": 2}]))
        self.assertEqual(c.balance(), {"HyPC": 98})

    def test_step_16_charge_fails_after_the_call(self):
        """The AIM did the work; the client gets 402 and no output."""
        c = self.funded(5)
        s, h, b = c.call("POST", "/aim/0/echo", b'{"abcdef": 1}')   # costs 13, min 13 > 5
        self.assertEqual(s, 402)
        c2 = self.funded(3)
        s, h, b = c2.call("GET", "/aim/0/whoami")                   # costs 1
        self.assertEqual(s, 200)
        self.assertEqual(c2.balance(), {"HyPC": 2})

    def test_public_endpoint_is_free_and_unsigned(self):
        s, h, b = http(self.stack.url + "/aim/0/time", headers={"tx-driver": "null"})
        self.assertEqual(s, 200)
        self.assertIn("time", json.loads(b))
        self.assertEqual(json.loads(h["value_used"]), {"HyPC": {"used": 0}})

    def test_text_media_type_from_the_aim(self):
        c = self.funded(100)
        s, h, b = c.call("POST", "/aim/0/echo", b'"plain"')
        self.assertEqual(s, 200)
        self.assertEqual(h["Content-Type"], "application/json")       # the AIM decided
        self.assertEqual(b, b'"plain"')


class Section8AimInterface(Base):
    def test_8_4_forwarded_headers(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/whoami", headers={"aim-header-X-Trace": "abc",
                                                         "content-type": "application/json"})
        d = json.loads(b)
        self.assertEqual(d["user"], c.sender)
        self.assertEqual(d["private"], "")
        seen = d["headers"]
        self.assertEqual(seen["tx-sender"], c.sender)
        self.assertEqual(seen["hypc_user"], c.sender)
        self.assertEqual(seen["x-trace"], "abc")
        self.assertNotIn("tx-nonce", seen)
        self.assertNotIn("tx-signature", seen)

    def test_8_3_post_body_content_type(self):
        c = self.funded(100)
        s, h, b = c.call("POST", "/aim/0/echo", b'{"k": "v"}')
        self.assertEqual(json.loads(b), {"k": "v"})

    def test_8_5_uri_cost_rules(self):
        from manager.aims import convert_costs
        node = self.stack.node
        rules = {"/model": {"ProcessingUnits": {"currency": "HyPC", "multi": 3, "add": 1},
                            "USD": {"currency": "USD", "fixed": 4}},
                 "default": {"HyPC": {"currency": "HyPC", "multi": 2}}}
        costs = [{"currency": "ProcessingUnits", "min": 1, "max": 2, "estimated_cost": 1}]
        out = convert_costs(node.config, node.db, rules, "/model", costs)
        # ProcessingUnits: 3*x+1 -> 4, 7, 4; USD fixed 4 -> 4 HyPC at rate 1; total 8, 11, 8
        self.assertEqual(out, {"HyPC": {"min": 8, "max": 11, "estimated_cost": 8}})
        out = convert_costs(node.config, node.db, rules, "/other",
                            [{"currency": "HyPC", "used": 5}], used=True)
        self.assertEqual(out, {"HyPC": {"used": 10}})
        out = convert_costs(node.config, node.db, {}, "/x", [{"currency": "USDC", "used": 5}], used=True)
        self.assertEqual(out, {"HyPC": {"used": 10}})          # USDC-HyPC rate 2
        out = convert_costs(node.config, node.db, {}, "/x", [{"currency": "DOGE", "used": 5}], used=True)
        self.assertEqual(out, {"HyPC": {"used": 0}})           # unknown pair: 0


class Section9Balances(Base):
    labels = {"royalty_fee": "100",
              "royalty_addresses": json.dumps([{"driver": "null", "network": "testnet",
                                                "address": "0xauthor"}])}

    def test_spend_order_across_currencies(self):
        c = Client(self.stack, currency="USDC")
        c.deposit(10)                                           # 10 USDC = 20 HyPC
        self.assertEqual(c.balance(), {"USDC": 10})
        s, h, b = c.call("POST", "/aim/0/echo", b'{"abcdef": 1}')   # 13 units
        self.assertEqual(s, 200)
        self.assertEqual(c.balance(), {"USDC": 4})              # 13 HyPC = 6.5 -> 6 USDC
        c2 = Client(self.stack)
        c2.deposit(5)
        h = c2.base_headers()
        h["currency-type"] = "USDC"
        h["tx-value"] = "10"
        c2.post("/balance", b"", h)
        self.assertEqual(c2.balance(), {"HyPC": 5, "USDC": 10})
        s, h, b = c2.call("POST", "/aim/0/echo", b'{"abcdef": 1}', headers={"tx-spend-order": "USDC"})
        self.assertEqual(s, 200)
        self.assertEqual(c2.balance(), {"HyPC": 5, "USDC": 4})
        s, h, b = c2.call("POST", "/aim/0/echo", b'{"abcdef": 1}')     # HyPC first: 5, then 4 USDC
        self.assertEqual(s, 200)
        self.assertEqual(c2.balance(), {"HyPC": 0, "USDC": 0})

    def test_royalties_booked(self):
        c = self.funded(1000)
        c.call("POST", "/aim/0/echo", b'{"0123456789": 1}')     # 17 units; fee 100/1000 -> 1
        rows = {r["address"]: r for r in self.stack.node.db.royalties()}
        self.assertEqual(rows["0xauthor"]["amount"], 1)
        self.assertGreaterEqual(rows["NODE_OPERATOR"]["amount"], 16)


class Section10Receipts(Base):
    def test_10_1_receipt_structure_and_signature(self):
        c = self.funded(100)
        body = b'{"a":1,"b":2}'
        before = len(self.stack.node.db.computations())
        s, h, b = c.call("POST", "/aim/0/add?x=1", body)
        self.assertEqual(s, 200)
        docs = self.stack.node.db.computations()
        self.assertEqual(len(docs), before + 1)
        doc = docs[0]
        lines = doc["input_message"].split("\n")
        self.assertEqual(len(lines), 6)
        self.assertEqual(lines[0], "localhost:18000/0/add?x=1")
        self.assertRegex(lines[1], r"^[0-9a-f]{64}$")           # the nonce hash
        self.assertEqual(lines[2], "null")                       # the driver
        self.assertRegex(lines[3], r"^[0-9a-f]{24}$")           # the ObjectId salt
        self.assertEqual(json.loads(lines[4]), {"tx-sender": c.sender, "hypc_user": c.sender,
                                                "hypc_is_private": ""})
        self.assertEqual(lines[4], '{"hypc_is_private":"","hypc_user":"%s","tx-sender":"%s"}'
                         % (c.sender, c.sender))
        self.assertEqual(lines[5], str(len(body)))
        out = doc["output_message"].split("\n")
        self.assertEqual(out[0], "200")
        self.assertEqual(json.loads(out[1])["Content-Type"], "application/json")
        self.assertEqual(out[2], str(len('{"sum": 3}')))
        self.assertEqual(doc["compute_message"], receipts.sha256(doc["input_message"]) + " "
                         + receipts.sha256(doc["output_message"]))
        self.assertEqual(doc["_id"], receipts.sha256(doc["compute_message"]))
        pub, sig = doc["worker_signature"]
        self.assertEqual((len(pub), len(sig)), (128, 128))
        self.assertEqual(pub, self.stack.node.keys.public_hex)
        self.assertTrue(receipts.verify_legacy(doc, Keys))
        self.assertTrue(Keys.verify_legacy(pub, sig, doc["_id"].encode()))
        self.assertFalse(Keys.verify_legacy(pub, sig, b"x" + doc["_id"].encode()))
        self.assertEqual(doc["node"], {"address": "localhost:18000", "license": None, "share": None})
        self.assertEqual(doc["value_used"], {"HyPC": {"used": 2}})
        sig_in = doc["input_signature"]
        self.assertEqual(sig_in["sender"], c.sender)
        self.assertEqual(sig_in["protocol_version"], "2")
        self.assertTrue(sig_in["message"].startswith("AIM ProtocolV2 Signature:\nPOST\n/aim/0/add?x=1\n"))
        self.assertEqual(auth.recover_eip191(sig_in["message"], sig_in["signature"]), c.sender.lower())
        self.assertIs(doc["posted"], False)

    def test_no_receipt_for_public_cost_only_or_failed(self):
        c = self.funded(100)
        before = len(self.stack.node.db.computations())
        c.call("GET", "/aim/0/time")
        c.call("POST", "/aim/0/add", b'{"a":1,"b":1}', cost_only=True)
        http(self.stack.url + "/aim/0/manifest.json")
        Client(self.stack).call("POST", "/aim/0/add", b'{"a":1,"b":1}')   # 402
        self.assertEqual(len(self.stack.node.db.computations()), before)

    def test_signature_is_sha1_ecdsa_and_not_deterministic(self):
        k = self.stack.node.keys
        a, b = k.sign_legacy(b"abc"), k.sign_legacy(b"abc")
        self.assertNotEqual(a, b)
        self.assertTrue(Keys.verify_legacy(k.public_hex, a, b"abc"))
        self.assertTrue(Keys.verify_legacy(k.public_hex, b, b"abc"))


class Section11Admin(Base):
    def test_private_endpoint_through_admin(self):
        c = self.funded(100)
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": n, "tx-signature": c.sign(n)})
        s, hh, b = http(self.stack.admin_url + "/aim/0/secret", "GET", None, h)
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["secret"], "the admin listener can see this")
        n = c.nonce()
        h.update({"tx-nonce": n, "tx-signature": c.sign(n)})
        s, hh, b = http(self.stack.admin_url + "/aim/0/whoami", "GET", None, h)
        self.assertEqual(json.loads(b)["private"], "1")
        s, hh, b = http(self.stack.admin_url + "/aim/0/manifest.json")
        self.assertIn("/secret", [e["uri"] for e in json.loads(b)["endpoints"]])

    def test_no_receipt_for_admin_calls(self):
        """COMPAT.md 13.5: the old node crashed here; this one answers and
        records nothing."""
        c = self.funded(100)
        before = len(self.stack.node.db.computations())
        n = c.nonce()
        h = c.base_headers()
        h.update({"tx-protocol": "1", "tx-nonce": n, "tx-signature": c.sign(n)})
        s, hh, b = http(self.stack.admin_url + "/aim/0/whoami", "GET", None, h)
        self.assertEqual(s, 200)
        self.assertEqual(len(self.stack.node.db.computations()), before)
        self.assertEqual(c.balance(), {"HyPC": 99})


class Section10_4Keys(Base):
    def test_keys_derive_from_signing_pem(self):
        k = self.stack.node.keys
        self.assertTrue(k.pem.startswith("-----BEGIN EC PRIVATE KEY-----"))
        self.assertRegex(k.public_hex, r"^[0-9a-f]{128}$")
        self.assertEqual(len(k.hotwallet_private_key()), 64)
        self.assertEqual(k.hotwallet_private_key(), hashlib.sha256(k.pem.encode()).hexdigest())
        addr = k.hotwallet_address()
        self.assertTrue(addr.startswith("0x") and len(addr) == 42)
        again = Keys(k.pem_path)
        self.assertEqual(again.public_hex, k.public_hex)


class SectionIsPrivateLabel(Base):
    labels = {"IS_PRIVATE": "1"}

    def test_label_makes_every_endpoint_private(self):
        c = self.funded()
        s, h, b = c.call("GET", "/aim/0/time")
        self.assertEqual(s, 403)
        s, h, b = http(self.stack.admin_url + "/aim/0/time")
        self.assertEqual(s, 200)


if __name__ == "__main__":
    unittest.main()
