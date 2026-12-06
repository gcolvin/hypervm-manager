#!/usr/bin/env python3
"""
The reference AIM: the smallest service that meets the AIM interface of
COMPAT.md section 8.  Standard library only.

    python3 aim/reference_aim.py [PORT]          # default 4000

It serves a manifest, answers cost queries, returns results, and reports
what it used in the `costs` header.  The node manager talks to it over
HTTP; a container is one way to run it (aim/Dockerfile), not the only way.

Endpoints:

    GET  /manifest.json   the manifest; the node reads uri, is_public, private_endpoint
    POST /add             {"a": n, "b": m} -> {"sum": n+m}; costs 2 units
    POST /echo            returns the body; costs one unit per byte
    GET  /time            public: no signature needed, costs nothing
    GET  /whoami          what the AIM learns about the caller; costs 1 unit
    GET  /secret          private_endpoint: reachable through the admin listener only
    GET  /passive_receipts  for the passive_receipts label (COMPAT.md 10.2)

A cost query is any request with a `cost_only` header (COMPAT.md 8.3).
The reply is {"costs": [{"currency": "HyPC", "min", "max", "estimated_cost"}]}.
A call replies with the result and the header `costs`, a JSON list of
{"currency": "HyPC", "used": n}.  Units are the node's: 10^-6 HyPC.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MANIFEST = {
    "name": "Reference AIM",
    "short_name": "reference",
    "version": "0.1",
    "documentation_url": "https://github.com/gcolvin/hypervm/tree/main/aim",
    "license": "MIT",
    "terms_of_service": "",
    "author": "hypervm",
    "endpoints": [
        {
            "uri": "/add",
            "input_methods": ["POST"],
            "input_query": "",
            "input_headers": {},
            "input_body": {"a": "<int>", "b": "<int>"},
            "output": {"sum": "<int>"},
            "currency": "HyPC",
            "price_per_call": {"estimated_cost": 2, "min": 2, "max": 2},
            "documentation": "Adds two integers.  Costs 2 units.",
            "example_calls": [{"method": "POST", "query": "", "headers": "",
                               "body": {"a": 2, "b": 3}, "output": {"sum": 5}}],
            "is_public": False,
            "private_endpoint": False,
        },
        {
            "uri": "/echo",
            "input_methods": ["POST"],
            "input_query": "",
            "input_headers": {},
            "input_body": "<JSON>",
            "output": "<the body>",
            "currency": "HyPC",
            "price_per_call": {"estimated_cost": 0, "min": 0, "max": 1000000},
            "documentation": "Returns the body.  Costs one unit per byte of body.",
            "example_calls": [{"method": "POST", "query": "", "headers": "",
                               "body": {"x": 1}, "output": {"x": 1}}],
            "is_public": False,
            "private_endpoint": False,
        },
        {
            "uri": "/time",
            "input_methods": ["GET"],
            "input_query": "",
            "input_headers": {},
            "input_body": "",
            "output": {"time": "<float>"},
            "currency": "HyPC",
            "price_per_call": {"estimated_cost": 0, "min": 0, "max": 0},
            "documentation": "The AIM's clock.  Public: no signature, no cost.",
            "example_calls": [{"method": "GET", "query": "", "headers": "",
                               "output": {"time": 1736600000.0}}],
            "is_public": True,
            "private_endpoint": False,
        },
        {
            "uri": "/whoami",
            "input_methods": ["GET"],
            "input_query": "",
            "input_headers": {},
            "input_body": "",
            "output": {"user": "<address>", "private": "<'' or '1'>", "headers": "<dict>"},
            "currency": "HyPC",
            "price_per_call": {"estimated_cost": 1, "min": 1, "max": 1},
            "documentation": "What the AIM learns about the caller.  Costs 1 unit.",
            "example_calls": [{"method": "GET", "query": "", "headers": "",
                               "output": {"user": "0x...", "private": "", "headers": {}}}],
            "is_public": False,
            "private_endpoint": False,
        },
        {
            "uri": "/secret",
            "input_methods": ["GET"],
            "input_query": "",
            "input_headers": {},
            "input_body": "",
            "output": {"secret": "<string>"},
            "currency": "HyPC",
            "price_per_call": {"estimated_cost": 0, "min": 0, "max": 0},
            "documentation": "Reachable through the node's admin listener only.",
            "example_calls": [],
            "is_public": False,
            "private_endpoint": True,
        },
    ],
}

PRICE = {"/add": 2, "/whoami": 1, "/time": 0, "/secret": 0, "/passive_receipts": 0}

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Credentials": "false",
}


def cost_of(path, body):
    """The price of one call, in units.  /echo charges per byte."""
    if path == "/echo":
        return len(body)
    return PRICE.get(path, 0)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "reference-aim/0.1"

    # ---- replies ---------------------------------------------------------------

    def reply(self, status, data, costs=None, content_type="application/json"):
        if isinstance(data, bytes):
            body = data
        elif content_type == "application/json":
            body = json.dumps(data).encode("utf-8")
        else:
            body = str(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if costs is not None:
            self.send_header("costs", json.dumps(costs))
        for k, v in CORS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def cost_reply(self, units):
        self.reply(200, {"costs": [{"currency": "HyPC", "min": units,
                                    "max": units, "estimated_cost": units}]})

    # ---- requests --------------------------------------------------------------

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def route(self, method):
        path = self.path.split("?", 1)[0]
        body = self.body()
        cost_only = bool(self.headers.get("cost_only") or self.headers.get("cost-only"))

        if path == "/manifest.json" and method == "GET":
            return self.reply(200, MANIFEST)

        known = {e["uri"]: e for e in MANIFEST["endpoints"]}
        known["/passive_receipts"] = {"input_methods": ["GET"]}
        if path not in known:
            return self.reply(404, {"error": "no such endpoint: " + path}, costs=[])
        if method not in known[path]["input_methods"]:
            return self.reply(405, {"error": method + " not allowed on " + path}, costs=[])

        units = cost_of(path, body)
        if cost_only:
            return self.cost_reply(units)
        used = [{"currency": "HyPC", "used": units}] if units else []

        if path == "/add":
            try:
                d = json.loads(body)
                return self.reply(200, {"sum": int(d["a"]) + int(d["b"])}, costs=used)
            except (ValueError, KeyError, TypeError) as e:
                return self.reply(400, {"error": "body must be {\"a\": int, \"b\": int}: " + str(e)}, costs=[])
        if path == "/echo":
            # The node does not forward the client's Content-Type (COMPAT.md 8.4),
            # so the AIM decides: JSON if it parses, else text.
            try:
                json.loads(body)
                return self.reply(200, body, costs=used, content_type="application/json")
            except ValueError:
                return self.reply(200, body, costs=used, content_type="text/plain")
        if path == "/time":
            return self.reply(200, {"time": time.time()}, costs=used)
        if path == "/whoami":
            return self.reply(200, {"user": self.headers.get("hypc_user", ""),
                                    "private": self.headers.get("hypc_is_private", ""),
                                    "headers": {k.lower(): v for k, v in self.headers.items()}},
                              costs=used)
        if path == "/secret":
            return self.reply(200, {"secret": "the admin listener can see this"}, costs=used)
        if path == "/passive_receipts":
            return self.reply(200, {"ok": True, "time": time.time()}, costs=used)

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_OPTIONS(self):
        self.reply(200, b"", content_type="text/plain")

    def log_message(self, fmt, *args):
        sys.stderr.write("aim: " + (fmt % args) + "\n")


def main(argv):
    port = int(argv[0]) if argv else 4000
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("reference AIM on port %d" % port, file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1:])
