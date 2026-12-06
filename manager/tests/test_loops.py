"""
COMPAT.md section 12: the loops.  AIM health, gossip between two nodes,
the monitor log in the form the admin UI parses, passive receipts.
"""
import json
import time
import unittest

from manager import loops, receipts
from manager.keys import Keys
from manager.tests.harness import Stack, http


class LoopsTest(unittest.TestCase):
    def test_aim_health(self):
        stack = Stack({"loops": {"aim_health": 0, "gossip": 0, "merkle": 0,
                                 "passive_receipts": 0, "monitor": 0}})
        try:
            L = loops.start(stack.node)
            self.assertTrue(L.check_aim(0))
            self.assertFalse(L.check_aim(1))
            docs = {d["slot"]: d["status"] for d in stack.node.registry.documents()}
            self.assertEqual(docs, {0: "running", 1: "offline"})
            s, h, b = http(stack.url + "/info")
            self.assertEqual(json.loads(b)["aim"]["aims"][0]["status"], "running")
        finally:
            stack.close()

    def test_gossip_between_two_nodes(self):
        a = Stack({"loops": {"aim_health": 0, "gossip": 0, "merkle": 0, "passive_receipts": 0, "monitor": 0}})
        a.config.data["node_address"] = "127.0.0.1:%d" % a.public.port
        b = Stack({"loops": {"aim_health": 0, "gossip": 0, "merkle": 0, "passive_receipts": 0, "monitor": 0},
                   "seed_hosts": [a.config["node_address"]]})
        b.config.data["node_address"] = "127.0.0.1:%d" % b.public.port
        try:
            lb = loops.start(b.node)
            lb.gossip()                                   # registers with a, learns a
            s, h, body = http(a.url + "/nodes")
            self.assertIn(b.config["node_address"], json.loads(body)["nodes"])
            self.assertIn(a.config["node_address"], b.node.db.node_addresses())
            lb.gossip()                                   # polls a's /info
            entry = [n for n in b.node.db.nodes() if n["address"] == a.config["node_address"]][0]
            self.assertEqual(entry["status"], "alive")
            self.assertEqual(json.loads(entry["info"])["status"], "alive")
            la = loops.start(a.node)
            for _ in range(4):
                la.gossip()                               # b is reachable: alive
            entry = [n for n in a.node.db.nodes() if n["address"] == b.config["node_address"]][0]
            self.assertEqual(entry["status"], "alive")
            b.public.stop()                               # b goes away
            for _ in range(3):
                la.gossip()
            self.assertNotIn(b.config["node_address"], a.node.db.node_addresses())
        finally:
            b.admin.stop(); b.aim_httpd.shutdown(); b.aim_httpd.server_close(); b.node.close()
            a.close()

    def test_monitor_log_parses_like_the_ui(self):
        stack = Stack({"loops": {"aim_health": 0, "gossip": 0, "merkle": 0, "passive_receipts": 0, "monitor": 0}})
        try:
            L = loops.start(stack.node)
            L.monitor()
            s, h, b = http(stack.admin_url + "/logs/monitor?num_lines=1")
            line = json.loads(b)["monitor"].split("\n")[0]
            data = json.loads(line[26:])                  # what Monitor.tsx does
            self.assertIn("timestamp", data)
            self.assertIn("memory", data)
        finally:
            stack.close()

    def test_passive_receipts(self):
        stack = Stack({"loops": {"aim_health": 0, "gossip": 0, "merkle": 0, "passive_receipts": 0, "monitor": 0}},
                      labels={"passive_receipts": json.dumps({"uri": "/passive_receipts", "period": 1})})
        try:
            L = loops.start(stack.node)
            L.passive_receipts()
            docs = stack.node.db.computations()
            self.assertEqual(len(docs), 1)
            doc = docs[0]
            lines = doc["input_message"].split("\n")
            self.assertEqual(lines[0], "localhost:18000/0//passive_receipts")
            self.assertEqual(lines[1], '{"passive":true}')
            self.assertTrue(receipts.verify_legacy(doc, Keys))
            self.assertEqual(doc["value_used"], {})
            L.passive_receipts()                          # within the period: no new receipt
            self.assertEqual(len(stack.node.db.computations()), 1)
        finally:
            stack.close()
