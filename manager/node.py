"""
The node: configuration, state, keys, the payment driver, the AIM
registry, and the two operations every listener shares: /info and the
/aim call of COMPAT.md section 7.
"""
import json
import os
import platform
import shutil
import sys
import threading
import time

from . import aims, auth, balances, receipts
from .config import Config, VERSION, MANAGER_VERSION
from .db import DB
from .keys import Keys, Setup
from .drivers import load as load_driver
from .logs import Logger
from .web import Response, json_response, text


class Node:
    def __init__(self, config=None, log=None, echo=True):
        self.config = config if isinstance(config, Config) else Config(config)
        self.logger = Logger(self.config.file("logs"), echo=echo)
        self.log = log or self.logger.for_name("server")
        self.db = DB(self.config.file("manager.db"))
        self.keys = Keys(self.config.file("signing.pem"))
        self.setup = Setup(self.config.file("setup.json"))
        self.driver = load_driver(self.config, self.keys, self.db)
        self.registry = aims.Registry(self.config)
        self.started = time.time()
        self.vm = None                     # set by vm.attach (step 4)
        self.loops = None                  # set by loops.start (step 6)
        self.lock = threading.Lock()

    def close(self):
        self.db.close()

    def reload(self):
        """Re-read the configuration file in place, so every holder of
        self.config sees the new values."""
        if not self.config.path:
            return
        fresh = Config(self.config.path)
        self.config.data.clear()
        self.config.data.update(fresh.data)
        self.log("configuration reloaded from " + self.config.path)

    # ---- /info (COMPAT.md 3.1) ---------------------------------------------------

    def info(self, mini=False):
        c = self.config
        d = {
            "status": "alive",
            "name": c["node_name"],
            "address": c["node_address"],
            "node_version": VERSION,
            "node_id": c["node_id"],
            "protocol_version": "2",
            "network": c["network"],
            "tm": self.driver.info(),
            "vm": {"version": "0.0.1"},
            "aim": {"interface_version": "0.0.1", "aims": self.registry.documents()},
            "platform": self.platform(),
            "hardware": self.hardware(),
            "priority": c["priority"],
            "license": self.setup.get("license_number"),
            "hypervm": {"version": MANAGER_VERSION,
                        "address": c["hypervm"]["address"], "vm": c["hypervm"]["vm"],
                        "attached": self.vm is not None},
            "geo_ip": None,
            "accepting_currencies": c["accepting_currencies"],
            "license_freelancing": c["license_freelancing"],
            "license_freelancing_active": False,
            "manager": {"version": MANAGER_VERSION, "uptime": int(time.time() - self.started)},
        }
        share = self.setup.get("share_number")
        if share is not None:
            d["share_number"] = share
        if mini:
            d.pop("status", None)
            d.pop("network", None)
        return d

    @staticmethod
    def platform():
        m = platform.machine().lower()
        return "arm64" if m in ("arm64", "aarch64") else "x86_64"

    @staticmethod
    def monitoring():
        """The admin route /monitoring and the monitor log: what the old
        MonitorService.basic_stats reported, from /proc where there is one."""
        mem = {"total": None, "available": None, "used": None, "percent": None}
        try:
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    info[k] = int(v.strip().split()[0]) * 1024
            mem["total"] = info.get("MemTotal")
            mem["available"] = info.get("MemAvailable")
            if mem["total"] and mem["available"] is not None:
                mem["used"] = mem["total"] - mem["available"]
                mem["percent"] = round(100.0 * mem["used"] / mem["total"], 1)
        except (OSError, ValueError):
            try:
                mem["total"] = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            except (ValueError, OSError, AttributeError):
                pass
        load = None
        try:
            load = os.getloadavg()[0]
        except (OSError, AttributeError):
            pass
        disk = shutil.disk_usage("/")
        return {
            "timestamp": time.time(),
            "cpu": {"cpu_count": os.cpu_count(), "cpu_freq": [0.0, 0.0, 0.0], "load": load,
                    "percent": None},
            "memory": mem,
            "disk": {"total": disk.total, "usage": disk.used, "free": disk.free,
                     "percent": round(100.0 * disk.used / disk.total, 1) if disk.total else 0},
            "gpu": {"status": "No gpu"},
        }

    @staticmethod
    def hardware():
        total = None
        try:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (ValueError, OSError, AttributeError):
            pass
        disk = shutil.disk_usage("/")
        return {"memory": total, "cpu_count": os.cpu_count(), "cpu_freq": None,
                "disk_space": disk.total, "disk_space_free": disk.free,
                "gpu_count": 0, "gpus": []}

    # ---- the transaction headers -------------------------------------------------

    def parse(self, req, cost_only=False):
        return self.driver.parse(req.headers, req.header_list, cost_only)

    # ---- the /aim call (COMPAT.md 7) ---------------------------------------------

    def aim_call(self, req, private=False):
        nn = {}                                     # the next_nonce headers

        # 1. body
        body = req.body
        if req.method in ("POST", "PUT", "PATCH"):
            try:
                json.loads(body)
            except ValueError as e:
                return text("Invalid request JSON body: " + str(e), 400)
        else:
            body = None

        # 2. headers
        cost_only = bool(req.headers.get("cost_only") or req.headers.get("cost-only"))
        verified, message, txid, tx = self.parse(req, cost_only)

        # 3. balance
        balance = self.db.balance(tx["sender"])

        # 4. signature check
        sv = auth.verify(self.db, self.driver, tx, req.method, req.path_with_query, body)
        nn = {"next_nonce": sv.get("next_nonce", ""), "next-nonce": sv.get("next_nonce", "")}

        # 5. slot and path
        apath = req.params.get("apath", "")
        slot_s, _, aim_seg = (apath + "/" if "/" not in apath else apath).partition("/")
        if req.query:
            aim_seg = aim_seg + "?" + req.query
        if not slot_s.isdigit() or self.registry.spec(int(slot_s)) is None:
            return text("No such AIM slot.", 404, nn)
        slot = int(slot_s)
        uri = "/" + aim_seg.partition("?")[0]

        # 6. manifest
        try:
            manifest_doc = aims.manifest(self.registry, slot)
        except aims.AIMError as e:
            return text("AIM connection error: " + str(e), 500, nn)
        endpoint = aims.find_endpoint(manifest_doc, aim_seg) or {}
        endpoint_public = bool(endpoint.get("is_public"))
        labels = self.registry.labels(slot)
        if not private and (endpoint.get("private_endpoint") is True or labels.get("IS_PRIVATE")):
            return text("Endpoint is private.", 403, nn)

        # 7. public override
        if aim_seg.partition("?")[0] == "manifest.json" or cost_only:
            endpoint_public = True

        # 8. signature gate
        if "error" in sv and not endpoint_public:
            return text(sv["error"], 400, nn)

        # 9. license gate
        if self.config["network"] == "mainnet" and not self.setup.get("license_number"):
            return text("Node does not have an assigned license", 500, nn)

        # 10. cost query
        uri_cost = self.registry.uri_cost(slot)
        zero = {"HyPC": {"min": 0, "max": 0, "estimated_cost": 0}}
        if not endpoint_public or cost_only:
            try:
                qstatus, qheaders, qtext, costs = aims.cost_query(
                    self.registry, slot, aim_seg, req.method, body, tx["sender"])
            except aims.AIMError as e:
                return text("AIM cost error: " + str(e), 500, nn)
            if costs is None:
                if qstatus >= 300:            # the AIM refused the request; pass that on
                    return self.finish(qtext, qstatus, qheaders, {"HyPC": {"used": 0}},
                                       verified, message, tx, sv)
                return text("AIM cost error: the cost reply is not {\"costs\": [...]}", 500, nn)
            estimate = aims.convert_costs(self.config, self.db, uri_cost, uri, costs)
        else:
            estimate = zero

        # 11. cost-only answer
        if cost_only:
            return self.finish(json.dumps(estimate), 200, {"Content-Type": "application/json"},
                               zero, verified, message, tx, sv)

        # 12. minimum balance
        if balances.total_in_hypc(self.config, self.db, balance) < estimate["HyPC"]["min"]:
            return self.finish("Insufficient balance.", 402, {}, {"HyPC": {"used": 0}},
                               verified, message, tx, sv)

        # 13. the call
        record = not endpoint_public and not private
        try:
            status, headers, result, costs, receipt = aims.forward(
                self.registry, self.keys, self.config, slot, aim_seg, req.method, body, tx,
                private, record)
        except aims.AIMError as e:
            return self.finish("AIM connection error: " + str(e), 500, {},
                               {"HyPC": {"used": 0}}, verified, message, tx, sv)

        # 14. cost used
        value_used = aims.convert_costs(self.config, self.db, uri_cost, uri, costs, used=True)

        # 15. manifest filter
        if aim_seg.partition("?")[0] == "manifest.json" and not private:
            try:
                doc = json.loads(result)
                doc["endpoints"] = [e for e in doc.get("endpoints", [])
                                    if e.get("private_endpoint") is not True]
                result = json.dumps(doc)
            except (ValueError, AttributeError, TypeError):
                pass

        # 16. charge
        paid = balances.charge(self.config, self.db, tx["sender"], value_used,
                               tx.get("spend_order", []), labels, slot, self.driver.name)
        if (not paid and not endpoint_public) or status == 402:
            status, result, value_used = 402, "Insufficient balance.", {"HyPC": {"used": 0}}
        elif paid and record and receipt is not None:
            self.db.store_computation(receipts.proof(
                receipt, self.config["node_address"], self.setup.get("license_number"),
                self.setup.get("share_number"), value_used, sv))

        # 17. response
        return self.finish(result, status, headers, value_used, verified, message, tx, sv)

    def finish(self, result, status, aim_headers, value_used, verified, message, tx, sv):
        headers = {k: v for k, v in dict(aim_headers).items() if k.lower() != "content-length"}
        media_type = "text/plain"
        for k, v in list(headers.items()):
            if k.lower() == "content-type":
                media_type = v
                del headers[k]
        vu = json.dumps(value_used)
        headers.update({
            "value_used": vu, "value-used": vu,
            "verified_input_tx": verified, "verified-input-tx": verified,
            "verification_message": message, "verification-message": message,
            "registered-deposit-tx": "",
            "latest-valid-tx": json.dumps(self.db.latest_valid(tx.get("sender") or "")),
            "next_nonce": sv.get("next_nonce", ""), "next-nonce": sv.get("next_nonce", ""),
        })
        return Response(result, status, headers, media_type)

    # ---- /balance (COMPAT.md 3.5) ------------------------------------------------

    def balance_call(self, req):
        cost_only = req.method == "GET"
        verified, message, txid, tx = self.parse(req, cost_only)
        registered = ""
        if verified == "true" and message == "Processed: Valid Payment":
            event = dict(tx)
            event.pop("raw_headers", None)
            event["tx_id"] = txid
            self.db.notify("Node_Deposit", event)
        elif txid and not cost_only and message != "Already processed":
            registered = self.db.register_pending(txid, tx, req.headers, message)
        return json_response({
            "balance": {tx["sender"]: self.db.balance(tx["sender"])},
            "verified": verified,
            "verification_message": message,
            "registered_deposit": registered,
            "latest_valid_tx": self.db.latest_valid(tx.get("sender") or ""),
        })
