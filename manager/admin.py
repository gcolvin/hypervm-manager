"""
The admin listener: the routes of COMPAT.md section 11, on localhost.

Every old path answers.  What the admin UI needs is real: info, config,
AIMs, balances, transactions, notifications, logs, monitoring, the
delegate key.  What needs a merklizer, a Docker registry or an upgrade
bucket answers "not configured" in the shape the UI reads.  Two routes
are new: /receipts and /vm.
"""
import json
import time

from . import aims
from .web import Router, Response, json_response

NOT_CONFIGURED = {
    "merklizer": "Merklizer not configured.",
    "registry": "AIM image registry not configured.",
    "upgrade": "Upgrade not configured.",
    "freelancing": "License freelancing not configured.",
}


def build(node):
    r = Router()
    cfg = node.config

    def info(req):
        return json_response(node.info())

    def aim_private(req):
        return node.aim_call(req, private=True)

    def vm(req):
        if node.vm is None:
            return Response("VM not configured.", 503, media_type="text/plain")
        return node.vm.call(req)

    # ---- money --------------------------------------------------------------------

    def exchange_rates(req):
        return json_response(node.db.exchange_rates())

    def balances(req):
        users = {b["_id"]: b["currencies"] for b in node.db.all_balances()}
        royalties = {}
        for row in node.db.royalties():
            key = row["address"] + ":" + row["driver"] + ":" + row["network"]
            entry = royalties.setdefault(key, {
                "address": row["address"], "driver": row["driver"], "network": row["network"],
                "calls": 0, "currencies_total": {}})
            entry["calls"] += row["calls"]
            ct = entry["currencies_total"]
            ct[row["currency_type"]] = ct.get(row["currency_type"], 0) + row["amount"]
        native = node.driver.native_symbol() if node.driver.name != "null" else None
        return json_response({"native_currency_symbol": native, "node_balance": {},
                              "users_balance": users, "royalties": royalties})

    def hotwallet(req):
        return json_response({"is_low_currency_balance": False, "balance": 0,
                              "address": node.driver.address()})

    def transactions(req):
        q = req.query_params()
        rows, total = node.db.transactions(sort=int(q.get("sort", -1)), page=int(q.get("page", 1)),
                                           page_size=int(q.get("page_size", 10)))
        for row in rows:
            row["_id"] = row.pop("id")
            row["processed"] = bool(row["processed"])
        return json_response({"data": rows, "total_count": total})

    def royalties(req):
        q = req.query_params()
        rows = node.db.royalties(req.params.get("royalty_wallet_address"),
                                 q.get("driver"), q.get("network"))
        return json_response({"royalties": rows, "royalty_calls": sum(r["calls"] for r in rows)})

    def revenue(req):
        return json_response({})

    # ---- the license and the merklizer -------------------------------------------

    def chypc_license(req):
        return json_response({"error": NOT_CONFIGURED["merklizer"]})

    def license_status(req):
        n = req.params.get("license_number", "")
        if not n.isdigit():
            return json_response({"error": "Invalid license number."})
        return json_response({"status": None, "delegate_data": None,
                              "error": NOT_CONFIGURED["merklizer"]})

    def uptime_report(req):
        n = req.params.get("license_number", "")
        if not n.isdigit():
            return json_response({"error": "Invalid license number."})
        return json_response({"error": NOT_CONFIGURED["merklizer"]})

    def delegate_key(req):
        return json_response({"result": node.keys.public_hex})

    def message(req):
        return json_response({"error": NOT_CONFIGURED["freelancing"]}, 400)

    def signature_get(req):
        return json_response(node.setup.all())

    def signature_post(req):
        return json_response({"status": "error", "result": NOT_CONFIGURED["merklizer"]}, 400)

    def signature_delete(req):
        return json_response({"status": "error", "message": NOT_CONFIGURED["freelancing"]})

    # ---- AIMs --------------------------------------------------------------------

    def list_aim_images(req):
        return json_response([])

    def list_image_tags(req):
        return json_response({"result": []})

    def search_aim_images(req):
        return json_response([])

    def list_aims(req):
        return json_response(node.registry.documents())

    def list_aim(req):
        name = req.params.get("aim_name", "")
        doc = node.registry.document(int(name)) if name.isdigit() else None
        if doc is None:
            return json_response({"error": "aim not found"}, 404)
        return json_response(doc)

    def add_aim(req):
        """{"name", "tag"?, "address"?, "slot"?, "labels"?, "uri_cost"?, "environment"?}.
        Without Docker an AIM is a service at an address; "address" is
        required unless "slot" names a port the AIM already listens on."""
        try:
            data = json.loads(req.body)
            name = data["name"]
        except (ValueError, KeyError, TypeError):
            return json_response({"error": "body needs \"name\""}, 400)
        slot = data.get("slot")
        if slot is None:
            slot = node.registry.free_slot()
            if slot is None:
                return json_response({"error": "no free slot"}, 409)
        slot = int(slot)
        if node.registry.spec(slot) is not None:
            return json_response({"error": "slot %d is taken" % slot}, 409)
        spec = {"image_name": name, "image_tag": data.get("tag", "latest"),
                "labels": data.get("labels") or {}, "uri_cost": data.get("uri_cost") or {},
                "environment": data.get("environment") or {},
                "virtual": bool(data.get("virtual", False)),
                "whitelisted": bool(data.get("whitelisted", True))}
        if data.get("address"):
            spec["address"] = str(data["address"])
        node.registry.add(slot, spec)
        if node.loops:
            node.loops.check_aim(slot)
        return json_response(node.registry.document(slot))

    def aim_env(req):
        spec = node.registry.spec(req.params.get("aim_slot", ""))
        if spec is None:
            return json_response({"error": "aim not found"}, 404)
        return json_response({"environment": spec.get("environment") or {}})

    def aim_labels(req):
        spec = node.registry.spec(req.params.get("aim_slot", ""))
        if spec is None:
            return json_response({"error": "aim not found"}, 404)
        return json_response(spec.get("labels") or {})

    def update_aim(req):
        slot = req.params.get("aim_slot", "")
        spec = node.registry.spec(slot)
        if spec is None:
            return json_response({"error": "aim not found"}, 404)
        try:
            data = json.loads(req.body)
        except ValueError:
            return json_response({"error": "invalid JSON"}, 400)
        for key in ("uri_cost", "labels", "address", "image_name", "image_tag"):
            if key in data:
                spec[key] = data[key]
        if "env" in data:
            spec["environment"] = data["env"]
        if "environment" in data:
            spec["environment"] = data["environment"]
        node.registry.add(int(slot), spec)
        return json_response({"status": "ok"})

    def retry_aim(req):
        slot = req.params.get("aim_slot", "")
        if node.registry.spec(slot) is None:
            return json_response({"error": "aim not found"}, 404)
        if node.loops:
            node.loops.check_aim(int(slot))
        return json_response({"status": "ok"})

    def remove_aim(req):
        slot = req.params.get("aim_slot", "")
        if node.registry.spec(slot) is None:
            return json_response({"error": "aim not found"}, 404)
        node.registry.remove(int(slot))
        return json_response({"status": "ok"})

    # ---- the node ----------------------------------------------------------------

    def config_get(req):
        return json_response(cfg.summary())

    def config_patch(req):
        try:
            data = json.loads(req.body)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return json_response({"error": "invalid JSON"}, 400)
        cfg.merge(data)
        cfg.save()
        headers = {"Set-Cookie": "node_reset_pending=pending; Max-Age=300; Path=/"}
        return json_response({"status": "ok", "message": "config updated successfully.",
                              "config_path": cfg.path}, headers=headers)

    def logs(req):
        q = req.query_params()
        num_lines = int(q.get("num_lines", 200))
        skip = int(q.get("skip", 0))
        name = req.params.get("log_name")
        names = [name] if name else list(node.logger.lines.keys())
        out = {}
        for n in names:
            if n.startswith("monitor-"):
                out[n] = node.logger.tail("monitor", num_lines, skip)
            else:
                out[n] = node.logger.tail(n, num_lines, skip)
        return json_response(out)

    def monitoring(req):
        return json_response(node.monitoring())

    def upgrade_get(req):
        return json_response({"available_version": False})

    def upgrade_post(req):
        return json_response({"status": "error", "message": NOT_CONFIGURED["upgrade"]})

    def reset(req):
        """The old node restarted its system service.  This node re-reads
        its configuration file, which is what a restart was for."""
        node.reload()
        return json_response({"message": "restarting service"})

    def notifications_get(req):
        q = req.query_params()
        rows, total = node.db.notifications(int(q.get("page", 1)), int(q.get("page_size", 10)))
        unseen = q.get("query", "all") == "unseen"
        if unseen:
            rows = [r for r in rows if not r["read"]]
        data = []
        for r in rows:
            code = {"Node_Deposit": "deposit_made", "Low_Disk_Space": "low_space"}.get(r["kind"], r["kind"])
            data.append({"_id": str(r["id"]), "subject": r["kind"], "code": code, "read": r["read"],
                         "inserted_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["time"])),
                         "data": r["data"]})
        return json_response({"data": data, "total_count": total})

    def notifications_patch(req):
        try:
            body = json.loads(req.body)
        except ValueError:
            return json_response({"error": "invalid JSON"}, 400)
        node.db.mark_notifications(body.get("ids", []), body.get("read", True))
        return json_response({"status": "ok"})

    def receipts(req):
        """New: the last receipts, newest first (COMPAT.md 10.3 and 15)."""
        limit = int(req.query_params().get("limit", 50))
        return json_response({"receipts": node.db.computations(limit)})

    def options(req):
        return Response(b"", 200, {"Access-Control-Max-Age": "86400"}, "text/plain")

    r.add("/info", info)
    r.add("/aim/{apath:path}", aim_private, ["GET", "POST"])
    r.add("/vm", vm, ["POST"])
    r.add("/exchange_rates", exchange_rates)
    r.add("/balances", balances)
    r.add("/balances/hotwallet", hotwallet)
    r.add("/transactions", transactions)
    r.add("/chypc_license", chypc_license)
    r.add("/license_status/{license_number}", license_status)
    r.add("/uptime_report/{license_number}", uptime_report)
    r.add("/delegate_key", delegate_key)
    r.add("/message/{license_number}/{account_address}/{chypc_number}", message)
    r.add("/message/{license_number}/{account_address}/{chypc_number}/{chain}", message)
    r.add("/signature", signature_get, ["GET"])
    r.add("/signature", signature_post, ["POST"])
    r.add("/signature/{license_number}", signature_delete, ["DELETE"])
    r.add("/list_aim_images", list_aim_images)
    r.add("/list_image_tags/{image_name}", list_image_tags)
    r.add("/search_aim_images", search_aim_images)
    r.add("/list_aims", list_aims)
    r.add("/list_aim/{aim_name}", list_aim)
    r.add("/add_aim", add_aim, ["POST"])
    r.add("/aim_env/{aim_slot}", aim_env)
    r.add("/list_aim_labels/{aim_slot}", aim_labels)
    r.add("/update_aim/{aim_slot}", update_aim, ["POST"])
    r.add("/retry_aim/{aim_slot}", retry_aim, ["POST"])
    r.add("/remove_aim/{aim_slot}", remove_aim, ["POST"])
    r.add("/config", config_get, ["GET"])
    r.add("/config", config_patch, ["PATCH"])
    r.add("/logs", logs)
    r.add("/logs/{log_name}", logs)
    r.add("/upgrade", upgrade_get, ["GET"])
    r.add("/upgrade", upgrade_post, ["POST"])
    r.add("/monitoring", monitoring)
    r.add("/reset", reset, ["POST"])
    r.add("/royalties", royalties)
    r.add("/royalties/{royalty_wallet_address}", royalties)
    r.add("/revenue", revenue)
    r.add("/notifications", notifications_get, ["GET"])
    r.add("/notifications", notifications_patch, ["PATCH"])
    r.add("/receipts", receipts)
    r.add("/{path:path}", options, ["OPTIONS"])
    return r
