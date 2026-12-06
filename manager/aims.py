"""
The AIM interface: COMPAT.md section 8.

An AIM is a service that speaks the interface, wherever it runs.  Each
slot maps to an address.  The old node ran a container per slot and
talked to localhost:<aim_start_port + slot>; this node talks to the
slot's configured address, which may be that, a process, or another host.
"""
import json
import threading
import time
import urllib.error
import urllib.request

from . import balances, receipts

STATUSES = ("offline", "starting", "downloading", "running", "virtual")


class AIMError(Exception):
    pass


class Registry:
    """The AIM documents of COMPAT.md 8.1, from the configuration plus
    what the health loop learns."""

    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()
        self.status = {}                      # slot -> {"status", "manifest", "checked"}

    def slots(self):
        return sorted(int(s) for s in self.config["aims"])

    def spec(self, slot):
        return self.config["aims"].get(str(slot))

    def port(self, slot):
        return int(self.config["aim_start_port"]) + int(slot)

    def address(self, slot):
        spec = self.spec(slot) or {}
        return spec.get("address") or ("127.0.0.1:" + str(self.port(slot)))

    def labels(self, slot):
        return dict((self.spec(slot) or {}).get("labels") or {})

    def uri_cost(self, slot):
        return dict((self.spec(slot) or {}).get("uri_cost") or {})

    def document(self, slot):
        """One AIM as /info and /list_aims show it (COMPAT.md 8.1)."""
        spec = self.spec(slot)
        if spec is None:
            return None
        with self.lock:
            st = dict(self.status.get(int(slot), {}))
        doc = {
            "slot": int(slot),
            "image_id": spec.get("image_id"),
            "image_name": spec.get("image_name", "aim-" + str(slot)),
            "image_tag": spec.get("image_tag", "latest"),
            "status": st.get("status", "offline"),
            "labels": spec.get("labels") or {},
            "uri_cost": spec.get("uri_cost") or {},
            "virtual": spec.get("virtual", False),
            "whitelisted": spec.get("whitelisted", True),
            "address": self.address(slot),
        }
        for k in ("container_id", "gpus", "tries", "last_passive_call", "next_download_try"):
            if k in spec:
                doc[k] = spec[k]
        if "last_passive_call" in st:
            doc["last_passive_call"] = st["last_passive_call"]
        return doc

    def documents(self):
        return [self.document(s) for s in self.slots()]

    def set_status(self, slot, status, manifest=None):
        with self.lock:
            st = self.status.setdefault(int(slot), {})
            st["status"] = status
            st["checked"] = time.time()
            if manifest is not None:
                st["manifest"] = manifest

    def note(self, slot, key, value):
        with self.lock:
            self.status.setdefault(int(slot), {})[key] = value

    def add(self, slot, spec):
        self.config["aims"][str(slot)] = spec
        self.config.save()

    def remove(self, slot):
        self.config["aims"].pop(str(slot), None)
        with self.lock:
            self.status.pop(int(slot), None)
        self.config.save()

    def free_slot(self):
        used = set(self.slots())
        for s in range(0, int(self.config["aim_end_port"]) - int(self.config["aim_start_port"]) + 1):
            if s not in used:
                return s
        return None


# ---- talking to an AIM -----------------------------------------------------------

def request(address, method, path, headers=None, body=None, timeout=300):
    """One HTTP request to an AIM.  Returns (status, headers, text).
    headers: as received, names in the case the AIM sent.  Raises
    AIMError when the AIM cannot be reached."""
    url = "http://" + address + ("/" + path.lstrip("/") if path else "/")
    hdrs = dict(headers or {})
    data = body if (method == "POST" and body is not None) else None
    if data is not None:
        hdrs.setdefault("Content-Type", "application/octet-stream")   # what aiohttp sent
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers.items()), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read().decode("utf-8", "replace")
    except Exception as e:
        raise AIMError(str(e))


def manifest(registry, slot):
    """GET /manifest.json, every call, no headers (COMPAT.md 7 step 6)."""
    status, headers, text = request(registry.address(slot), "GET", "manifest.json", timeout=20)
    try:
        return json.loads(text)
    except ValueError:
        raise AIMError("manifest.json is not JSON")


def find_endpoint(manifest_doc, aim_seg):
    """The endpoint whose uri is "/" + aim_seg without the query, or None."""
    uri = "/" + aim_seg.partition("?")[0]
    for e in manifest_doc.get("endpoints") or []:
        if e.get("uri") == uri:
            return e
    return None


def cost_query(registry, slot, aim_seg, method, body, sender):
    """COMPAT.md 8.3.  Returns (status, headers, text, costs); costs is
    the AIM's list, or None when the reply is not {"costs": [...]}."""
    status, headers, text = request(registry.address(slot), method, aim_seg,
                                    {"tx-sender": sender, "cost_only": "1"}, body)
    try:
        costs = json.loads(text)["costs"]
        if not isinstance(costs, list):
            costs = None
    except (ValueError, KeyError, TypeError):
        costs = None
    return status, headers, text, costs


def forward(registry, keys, config, slot, aim_seg, method, body, tx, private, record):
    """COMPAT.md 8.4 and 10.1.  Returns (status, headers, text, costs, receipt)."""
    input_headers = {"tx-sender": tx["sender"], "hypc_user": tx["sender"],
                     "hypc_is_private": "1" if private else ""}
    for name, value in tx["raw_headers"]:
        if name.startswith("aim-header-"):
            input_headers[name[len("aim-header-"):]] = value
    status, headers, text = request(registry.address(slot), method, aim_seg, input_headers, body)
    try:
        costs = json.loads(headers.get("costs") or headers.get("Costs") or "[]")
        if not isinstance(costs, list):
            costs = []
    except ValueError:
        costs = []
    receipt = None
    if record:
        receipt = receipts.legacy_receipt(
            keys, config["node_address"], slot, aim_seg, tx["nonce"], tx["driver"],
            input_headers, len(body) if body else 0, status, headers, text)
    return status, headers, text, costs, receipt


# ---- cost conversion (COMPAT.md 8.5) ----------------------------------------------

def convert_costs(config, db, uri_cost, uri, costs_list, used=False):
    """The AIM's cost list -> {"HyPC": {...}}.  used=False converts a
    query (min, max, estimated_cost); used=True a call (used)."""
    fields = ("used",) if used else ("min", "max", "estimated_cost")
    rules_uri = uri_cost.get(uri) or {}
    rules_default = uri_cost.get("default") or {}
    # the AIM's entries first; then every currency named in a rule with
    # amount 0, so a fixed rule applies even when the AIM did not name it
    entries = [c for c in costs_list if isinstance(c, dict)]
    entries.extend({"currency": c, **{f: 0 for f in fields}}
                   for c in list(rules_uri) + [c for c in rules_default if c not in rules_uri])
    seen = set()
    totals = {}
    for entry in entries:
        currency = entry.get("currency") or entry.get("currency_type")
        if not currency or currency in seen:
            continue
        seen.add(currency)
        rule = rules_uri.get(currency) or rules_default.get(currency) or \
            {"currency": currency, "multi": 1}
        target = rule.get("currency", currency)
        acc = totals.setdefault(target, {f: 0 for f in fields})
        for f in fields:
            amount = entry.get(f, 0) or 0
            if "fixed" in rule:
                amount = rule["fixed"]
            else:
                amount = rule.get("multi", 1) * amount + rule.get("add", 0)
            acc[f] += amount
    out = {f: 0 for f in fields}
    for currency, amounts in totals.items():
        for f in fields:
            if currency == "HyPC":
                out[f] += amounts[f]
            else:
                out[f] += balances.convert(config, db, amounts[f], currency, "HyPC")
    return {"HyPC": {f: _number(out[f]) for f in fields}}


def _number(x):
    return int(x) if float(x).is_integer() else x
