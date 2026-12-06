"""
COMPAT.md section 11: the admin listener.  Every old path answers; the
shapes are the ones the old admin UI reads (controller_ui/src/utils).
"""
import json
import unittest

from manager.tests.harness import Stack, Client, http


class Admin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack()
        cls.url = cls.stack.admin_url

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def get(self, path):
        s, h, b = http(self.url + path)
        return s, h, json.loads(b) if b else None

    def test_every_old_path_answers(self):
        paths = ["/info", "/exchange_rates", "/balances", "/balances/hotwallet", "/transactions",
                 "/chypc_license?license=1", "/license_status/1", "/uptime_report/1",
                 "/delegate_key", "/signature", "/list_aim_images", "/list_image_tags/x",
                 "/search_aim_images", "/list_aims", "/list_aim/0", "/aim_env/0",
                 "/list_aim_labels/0", "/config", "/logs", "/logs/server", "/upgrade",
                 "/monitoring", "/royalties", "/royalties/0xabc", "/revenue", "/notifications",
                 "/receipts", "/aim/0/manifest.json"]
        for p in paths:
            s, h, b = http(self.url + p)
            self.assertEqual(s, 200, p)
            json.loads(b)
        for p, m in (("/message/1/0xabc/2", "GET"), ("/message/1/0xabc/2/ethereum", "GET"),
                     ("/signature", "POST"), ("/signature/1", "DELETE"), ("/upgrade", "POST"),
                     ("/reset", "POST"), ("/notifications", "PATCH")):
            s, h, b = http(self.url + p, m, b"{}")
            self.assertIn(s, (200, 400), p)
            json.loads(b)

    def test_delegate_key_is_the_receipt_key(self):
        s, h, d = self.get("/delegate_key")
        self.assertEqual(d, {"result": self.stack.node.keys.public_hex})

    def test_config_get_and_patch(self):
        s, h, d = self.get("/config")
        for k in ("node_name", "node_address", "node_port", "admin_port", "network",
                  "payment_engine", "aim_start_port", "aim_end_port", "seed_hosts",
                  "currency_exchange", "priority", "grace_period", "royalty_threshold"):
            self.assertIn(k, d)
        s, h, b = http(self.url + "/config", "PATCH", json.dumps({"node_name": "renamed"}).encode())
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["status"], "ok")
        self.assertIn("node_reset_pending=pending", h["Set-Cookie"])
        self.assertEqual(self.get("/config")[2]["node_name"], "renamed")
        self.assertEqual(self.get("/info")[2]["name"], "renamed")
        saved = json.load(open(self.stack.config.path))
        self.assertEqual(saved["node_name"], "renamed")
        s, h, b = http(self.url + "/reset", "POST", b"")
        self.assertEqual(json.loads(b), {"message": "restarting service"})

    def test_aims(self):
        s, h, d = self.get("/list_aims")
        self.assertEqual([a["slot"] for a in d], [0, 1])
        self.assertEqual(d[0]["image_name"], "reference-aim")
        s, h, d = self.get("/list_aim/0")
        self.assertEqual(d["slot"], 0)
        s, h, d = self.get("/list_aim/9")
        self.assertEqual((s, d), (404, {"error": "aim not found"}))
        s, h, b = http(self.url + "/add_aim", "POST",
                       json.dumps({"name": "other", "tag": "1", "address": "127.0.0.1:%d" % self.stack.aim_port,
                                   "labels": {"royalty_fee": "50"}}).encode())
        self.assertEqual(s, 200, b)
        added = json.loads(b)
        self.assertEqual((added["slot"], added["image_name"], added["image_tag"]), (2, "other", "1"))
        s, h, d = self.get("/list_aim_labels/2")
        self.assertEqual(d, {"royalty_fee": "50"})
        s, h, b = http(self.url + "/add_aim", "POST", json.dumps({"name": "x", "slot": 2}).encode())
        self.assertEqual(s, 409)
        s, h, b = http(self.url + "/update_aim/2", "POST",
                       json.dumps({"uri_cost": {"default": {"HyPC": {"currency": "HyPC", "multi": 2}}},
                                   "env": {"KEY": "v"}}).encode())
        self.assertEqual(json.loads(b), {"status": "ok"})
        self.assertEqual(self.get("/aim_env/2")[2], {"environment": {"KEY": "v"}})
        self.assertEqual(self.get("/list_aim/2")[2]["uri_cost"]["default"]["HyPC"]["multi"], 2)
        c = Client(self.stack)
        c.deposit(100)
        s, hh, b = c.call("POST", "/aim/2/add", b'{"a":1,"b":1}')       # 2 units * 2
        self.assertEqual(json.loads(hh["value_used"]), {"HyPC": {"used": 4}})
        s, h, b = http(self.url + "/retry_aim/2", "POST", b"")
        self.assertEqual(json.loads(b), {"status": "ok"})
        s, h, b = http(self.url + "/remove_aim/2", "POST", b"")
        self.assertEqual(json.loads(b), {"status": "ok"})
        self.assertEqual([a["slot"] for a in self.get("/list_aims")[2]], [0, 1])
        self.assertNotIn("2", json.load(open(self.stack.config.path))["aims"])

    def test_balances_transactions_notifications(self):
        c = Client(self.stack)
        c.deposit(50, txid="np:admin-1")
        s, h, d = self.get("/balances")
        self.assertEqual(d["users_balance"][c.sender], {"HyPC": 50})
        self.assertIn("royalties", d)
        self.assertIsNone(d["native_currency_symbol"])
        s, h, d = self.get("/balances/hotwallet")
        self.assertEqual(set(d), {"is_low_currency_balance", "balance", "address"})
        s, h, d = self.get("/transactions?page_size=5")
        self.assertGreaterEqual(d["total_count"], 1)
        row = [r for r in d["data"] if r["_id"] == "np:admin-1"][0]
        self.assertIs(row["processed"], True)
        self.assertEqual((row["value"], row["currency_type"], row["sender"]), (50, "HyPC", c.sender))
        s, h, d = self.get("/notifications?query=unseen&sort=-1&page_size=3&page=1")
        self.assertGreaterEqual(d["total_count"], 1)
        n = d["data"][0]
        self.assertEqual(n["code"], "deposit_made")
        self.assertIs(n["read"], False)
        self.assertEqual(n["data"]["tx_id"], "np:admin-1")
        s, h, b = http(self.url + "/notifications", "PATCH", json.dumps({"ids": [n["_id"]], "read": True}).encode())
        self.assertEqual(json.loads(b), {"status": "ok"})
        s, h, d = self.get("/notifications?query=unseen")
        self.assertNotIn(n["_id"], [x["_id"] for x in d["data"]])
        s, h, b = http(self.url + "/notifications", "PATCH", json.dumps({"ids": "all", "read": False}).encode())
        s, h, d = self.get("/notifications?query=unseen")
        self.assertIn(n["_id"], [x["_id"] for x in d["data"]])

    def test_logs_and_monitoring(self):
        self.stack.node.loops_log = None
        s, h, d = self.get("/logs/server")
        self.assertIn("server", d)
        self.stack.node.logger.log("server", "a line for the test")
        s, h, d = self.get("/logs/server?num_lines=1")
        self.assertTrue(d["server"].endswith(" - a line for the test\n"))
        s, h, d = self.get("/monitoring")
        for k in ("timestamp", "cpu", "memory", "disk", "gpu"):
            self.assertIn(k, d)
        self.assertEqual(d["gpu"]["status"], "No gpu")
        self.assertIn("free", d["disk"])

    def test_receipts_route(self):
        c = Client(self.stack)
        c.deposit(100)
        c.call("POST", "/aim/0/add", b'{"a":1,"b":1}')
        s, h, d = self.get("/receipts?limit=5")
        self.assertGreaterEqual(len(d["receipts"]), 1)
        self.assertIn("worker_signature", d["receipts"][0])

    def test_not_configured_shapes(self):
        self.assertEqual(self.get("/license_status/1")[2]["status"], None)
        self.assertEqual(self.get("/license_status/x")[2], {"error": "Invalid license number."})
        self.assertIn("error", self.get("/uptime_report/1")[2])
        self.assertEqual(self.get("/upgrade")[2], {"available_version": False})
        self.assertEqual(self.get("/list_aim_images")[2], [])
        self.assertEqual(self.get("/list_image_tags/x")[2], {"result": []})
        self.assertEqual(self.get("/revenue")[2], {})
        s, h, b = http(self.url + "/message/1/0xabc/2", "GET")
        self.assertEqual(s, 400)
        self.assertIn("error", json.loads(b))
