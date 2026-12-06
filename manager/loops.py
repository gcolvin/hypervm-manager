"""
Background loops: COMPAT.md section 12.

Real: AIM health, node gossip, the monitor log, passive receipts, and
posting receipts to a merklizer when one is configured.  Named stubs,
so the configuration keys and log names match the old node: oracle,
royalty, upgrade, health, deposits.  Each loop is a thread with a
period from config["loops"]; 0 turns it off.
"""
import json
import random
import threading
import time
import urllib.request

from . import aims, receipts


class Loop(threading.Thread):
    def __init__(self, name, period, body, stop, log):
        super().__init__(name="loop-" + name, daemon=True)
        self.loop_name, self.period, self.body, self.stop_event, self.log = \
            name, period, body, stop, log

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.body()
            except Exception as e:                     # a loop must not die
                self.log("%s loop: %s: %s" % (self.loop_name, type(e).__name__, e))
            if self.stop_event.wait(self.period):
                return


class Loops:
    def __init__(self, node):
        self.node = node
        self.stop_event = threading.Event()
        self.threads = []
        self.log = node.logger.for_name("aim_service")
        self.net = node.logger.for_name("network")
        self.merkle = node.logger.for_name("merkle")
        self.mon = node.logger.for_name("monitor")
        self.passive_last = {}

    def start(self):
        periods = self.node.config["loops"]
        real = {"aim_health": self.aim_health, "gossip": self.gossip, "merkle": self.post_receipts,
                "passive_receipts": self.passive_receipts, "monitor": self.monitor}
        stubs = ("oracle", "royalty", "upgrade", "health", "deposits")
        for name, body in real.items():
            period = float(periods.get(name, 0) or 0)
            if period > 0:
                t = Loop(name, period, body, self.stop_event, self.log)
                t.start()
                self.threads.append(t)
        for name in stubs:
            if float(periods.get(name, 0) or 0) > 0:
                self.log("%s loop: not configured in this node; nothing runs" % name)
        return self

    def stop(self):
        self.stop_event.set()
        for t in self.threads:
            t.join(timeout=5)

    # ---- AIM health --------------------------------------------------------------

    def check_aim(self, slot):
        reg = self.node.registry
        try:
            manifest = aims.manifest(reg, slot)
            was = reg.status.get(int(slot), {}).get("status")
            reg.set_status(slot, "running", manifest)
            if was != "running":
                self.log("AIM slot %s running: %s %s" % (slot, manifest.get("name", "?"),
                                                        manifest.get("version", "")))
            return True
        except aims.AIMError as e:
            was = reg.status.get(int(slot), {}).get("status")
            reg.set_status(slot, "offline")
            if was != "offline":
                self.log("AIM slot %s offline: %s" % (slot, e))
            return False

    def aim_health(self):
        for slot in self.node.registry.slots():
            if self.stop_event.is_set():
                return
            self.check_aim(slot)

    # ---- gossip (COMPAT.md 3.7, 12) ----------------------------------------------

    def fetch_json(self, address, path, timeout=10):
        with urllib.request.urlopen("http://" + address + path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def gossip(self):
        node = self.node
        me = node.config["node_address"]
        for seed in node.config.get("seed_hosts") or []:
            if seed == me or self.stop_event.is_set():
                continue
            try:
                listed = self.fetch_json(seed, "/nodes").get("nodes", [])
                if me not in listed:
                    body = json.dumps({"address": me}).encode("utf-8")
                    req = urllib.request.Request("http://" + seed + "/nodes", data=body,
                                                 method="POST",
                                                 headers={"Content-Type": "application/json"})
                    urllib.request.urlopen(req, timeout=10).read()
                    self.net("registered with seed " + seed)
                for addr in listed:
                    if addr != me and addr not in node.db.node_addresses():
                        node.db.add_node(addr)
                if seed not in node.db.node_addresses():
                    node.db.add_node(seed)
            except Exception as e:
                self.net("seed %s: %s" % (seed, e))
        entry = node.db.oldest_node()
        if not entry or entry["address"] == me:
            return
        addr = entry["address"]
        try:
            info = self.fetch_json(addr, "/info")
            node.db.update_node(addr, info=info, status="alive")
        except Exception as e:
            dead = int(entry.get("dead_count") or 0) + 1
            if dead >= 3:
                node.db.remove_node(addr)
                self.net("dropped %s after %d misses" % (addr, dead))
            else:
                node.db.update_node(addr, status="dead", dead_count=dead)

    # ---- the monitor log -----------------------------------------------------------

    def monitor(self):
        self.mon(json.dumps(self.node.monitoring()))

    # ---- passive receipts (COMPAT.md 10.2) ---------------------------------------

    def passive_receipts(self):
        node = self.node
        for slot in node.registry.slots():
            labels = node.registry.labels(slot)
            spec = labels.get("passive_receipts")
            if not spec:
                continue
            try:
                spec = json.loads(spec) if isinstance(spec, str) else dict(spec)
            except ValueError:
                continue
            uri = spec.get("uri", "/passive_receipts")
            period = float(spec.get("period", 86400))
            last = self.passive_last.get(slot, 0)
            if time.time() - last < period:
                continue
            try:
                status, headers, text = aims.request(node.registry.address(slot), "GET", uri)
            except aims.AIMError as e:
                self.log("passive receipt slot %s: %s" % (slot, e))
                continue
            self.passive_last[slot] = time.time()
            node.registry.note(slot, "last_passive_call", self.passive_last[slot])
            receipt = receipts.passive_receipt(node.keys, node.config["node_address"], slot, uri,
                                               status, headers, text)
            sv = {"message": "", "signature": node.driver.sign(""), "sender": node.driver.address(),
                  "protocol": ""}
            node.db.store_computation(receipts.proof(
                receipt, node.config["node_address"], node.setup.get("license_number"),
                node.setup.get("share_number"), {}, sv))
            self.log("passive receipt for slot %s stored" % slot)

    # ---- posting to the merklizer (COMPAT.md 10.3) --------------------------------

    def post_receipts(self):
        node = self.node
        host = node.config.get("merklizer_host")
        license_number = node.setup.get("license_number")
        if not host or not license_number:
            return
        pending = [d for d in node.db.unposted_computations() if d.get("kind") != "vm"]
        if not pending:
            return
        try:
            block = self.fetch_json(host, "/block")
            block_hash = block.get("block_hash") or block.get("result", {}).get("block_hash", "")
        except Exception as e:
            self.merkle("merklizer %s: %s" % (host, e))
            return
        data = node.info(mini=True)
        if node.config.get("basic_info"):
            for k in ("tm", "vm", "aim"):
                data[k] = None
        computations = []
        for d in pending:
            d = dict(d)
            d["compute_hash"] = d.pop("_id")
            computations.append(d)
        data["computations"] = computations
        try:
            receipts.post_to_merklizer(node.keys, node.driver.sign, host, license_number, data,
                                       block_hash)
            node.db.mark_posted([d["compute_hash"] for d in computations])
            self.merkle("posted %d receipts" % len(computations))
        except Exception as e:
            self.merkle("post to %s failed: %s" % (host, e))


def start(node):
    node.loops = Loops(node).start()
    return node.loops
