"""
HTTP plumbing for the node manager: a request object, a response object,
a router, and a threaded server.  Standard library only.

The old node ran on Starlette.  Two of its habits are kept because
COMPAT.md depends on them: header names are lower-cased, and every
response carries the CORS headers of COMPAT.md section 2.
"""
import json
import sys
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Credentials": "false",
}


class Request:
    """One HTTP request.  headers: lower-case names, first value wins,
    as Starlette's Headers did; header_list keeps every (name, value)."""

    def __init__(self, method, target, header_list, body, client):
        self.method = method.upper()
        parsed = urllib.parse.urlsplit(target)
        self.path = parsed.path
        self.query = parsed.query
        self.target = target                      # path + "?" + query, as sent
        self.header_list = [(k.lower(), v) for k, v in header_list]
        self.headers = {}
        for k, v in self.header_list:
            self.headers.setdefault(k, v)
        self.body = body
        self.client = client
        self.params = {}                          # route parameters

    @property
    def path_with_query(self):
        return self.path + "?" + self.query if self.query else self.path

    def query_params(self):
        return dict(urllib.parse.parse_qsl(self.query, keep_blank_values=True))


class Response:
    def __init__(self, body=b"", status=200, headers=None, media_type="text/html"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.body = body
        self.status = status
        self.headers = dict(headers or {})
        self.media_type = media_type


def text(body, status=200, headers=None, media_type="text/html"):
    """The old node's CORSResponse: text, media type text/html by default."""
    return Response(body, status, headers, media_type)


def json_response(data, status=200, headers=None):
    """The old node's JSONCORSResponse."""
    return Response(json.dumps(data), status, headers, "application/json")


class Router:
    """Routes in order; the first full match wins; a path match with the
    wrong method is remembered and answered 405 only when nothing else
    matches (Starlette's rule, which lets an OPTIONS catch-all work)."""

    def __init__(self):
        self.routes = []                           # (segments, methods, handler)

    def add(self, path, handler, methods=("GET",)):
        self.routes.append((self._segments(path), {m.upper() for m in methods}, handler))

    @staticmethod
    def _segments(path):
        return [s for s in path.strip("/").split("/")] if path.strip("/") else []

    @staticmethod
    def _match(pattern, path):
        """pattern segments against path segments; {name} takes one
        segment, {name:path} takes the rest.  Returns params or None."""
        segs = [s for s in path.strip("/").split("/")] if path.strip("/") else []
        params = {}
        i = 0
        for p in pattern:
            if p.startswith("{") and p.endswith("}"):
                name = p[1:-1]
                if name.endswith(":path"):
                    params[name[:-5]] = "/".join(segs[i:])
                    return params
                if i >= len(segs):
                    return None
                params[name] = segs[i]
                i += 1
            else:
                if i >= len(segs) or segs[i] != p:
                    return None
                i += 1
        return params if i == len(segs) else None

    def dispatch(self, req):
        partial = None
        for pattern, methods, handler in self.routes:
            params = self._match(pattern, req.path)
            if params is None:
                continue
            if req.method in methods or (req.method == "HEAD" and "GET" in methods):
                req.params = params
                return handler(req)
            if partial is None:
                partial = (methods, params)
        if partial is not None:
            return Response("Method Not Allowed", 405, {"Allow": ", ".join(sorted(partial[0]))},
                            "text/plain")
        return Response("Not Found", 404, media_type="text/plain")


class Server:
    """A threaded HTTP server bound to host:port, serving a Router."""

    def __init__(self, host, port, router, name="manager", log=None):
        self.router = router
        self.name = name
        self.log = log or (lambda msg: sys.stderr.write(msg + "\n"))
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "hypervm-manager/0.1"

            def _handle(self):
                length = self.headers.get("Content-Length")
                body = self.rfile.read(int(length)) if length else b""
                req = Request(self.command, self.path, self.headers.items(), body,
                              self.client_address)
                try:
                    res = server.router.dispatch(req)
                except Exception:
                    server.log(server.name + ": " + traceback.format_exc())
                    res = Response("Internal Server Error", 500, media_type="text/plain")
                self.send_response(res.status)
                cors = {k.lower() for k in CORS}
                for k, v in res.headers.items():
                    if k.lower() in ("content-length", "content-type") or k.lower() in cors:
                        continue                  # the node's CORS values win, as before
                    self.send_header(k, "" if v is None else str(v))
                for k, v in CORS.items():
                    self.send_header(k, v)
                self.send_header("Content-Type", res.media_type)
                self.send_header("Content-Length", str(len(res.body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(res.body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _handle

            def log_message(self, fmt, *args):
                server.log("%s: %s %s" % (server.name, self.address_string(), fmt % args))

        self.httpd = ThreadingHTTPServer((host, port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True,
                                       name=self.name)
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
