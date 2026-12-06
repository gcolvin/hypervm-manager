"""
The public listener: the routes of COMPAT.md section 3.
"""
import json

from . import auth
from .web import Router, Response, json_response, text


def not_configured(what):
    return json_response({"status": "error", "message": what + " not configured."})


def build(node):
    r = Router()

    def info(req):
        return json_response(node.info())

    def exchange_rates(req):
        return json_response(node.db.exchange_rates())

    def nonce(req):
        sender = req.headers.get("sender", "")
        if not sender:
            return json_response({"error": "Invalid sender header"})
        return json_response({"nonce": auth.nonce_message(node.db, sender)})

    def deposits(req):
        q = req.query_params()
        sender, tx_id = q.get("sender"), q.get("tx_id")
        if sender is None and tx_id is None:
            return json_response({"error": "Sender or transaction ID is required"}, 400)
        status = q.get("status", "valid")
        sort = int(q.get("sort", -1))
        page, page_size = int(q.get("page", 1)), int(q.get("page_size", 10))
        if status == "valid":
            rows, total = node.db.transactions(sender, "valid", tx_id, sort, page, page_size)
        else:
            rows, total = node.db.pending(sender, status, tx_id, sort, page, page_size)
        for row in rows:
            row["_id"] = row.pop("id")
        if tx_id is not None:
            return json_response({"data": rows[0] if rows else None})
        return json_response({"data": rows, "total_count": total})

    def balance(req):
        return node.balance_call(req)

    def aim(req):
        return node.aim_call(req, private=False)

    def vm(req):
        if node.vm is None:
            return text("VM not configured.", 503)
        return node.vm.call(req)

    def nodes_get(req):
        return json_response({"nodes": node.db.node_addresses(req.query_params().get("network"))})

    def nodes_post(req):
        try:
            address = json.loads(req.body).get("address")
        except (ValueError, AttributeError):
            address = None
        if address:
            node.db.add_node(str(address))
        return json_response({"result": None})

    def freelancing(req):
        return not_configured("License freelancing")

    def signature(req):
        return json_response(node.setup.all())

    def options(req):
        return Response(b"", 200, {"Access-Control-Max-Age": "86400"}, "text/plain")

    r.add("/info", info)
    r.add("/exchange_rates", exchange_rates)
    r.add("/nonce", nonce)
    r.add("/deposits", deposits)
    r.add("/balance", balance, ["GET", "POST"])
    r.add("/aim/{apath:path}", aim, ["GET", "POST"])
    r.add("/vm", vm, ["POST"])
    r.add("/nodes", nodes_get, ["GET"])
    r.add("/nodes", nodes_post, ["POST"])
    r.add("/message/{license_number}/{account_address}/{chypc_number}/{chain}", freelancing)
    r.add("/signature", signature)
    r.add("/submit_license", freelancing, ["POST"])
    r.add("/remove_license", freelancing, ["POST"])
    r.add("/{path:path}", options, ["OPTIONS"])
    return r
