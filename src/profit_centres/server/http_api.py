"""Read-only HTTP API over the shared ReadService (docs/AUTH.md §7). WSGI, standard library only.

GET only, bearer tokens only, JSON only. No cookies, so no CSRF surface; no CORS headers, so a
browser on another origin cannot read responses. Error bodies are generic: the reason goes to
the server log, never to the client.

    GET /api/v1/whoami
    GET /api/v1/expense-summary?period=YYYY-MM
    GET /api/v1/exceptions[?period=YYYY-MM][&limit=N]
    GET /api/v1/my-pending-decisions?period=YYYY-MM
"""

from __future__ import annotations

import json
import logging
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from profit_centres.auth.authz import AccessDenied
from profit_centres.auth.session import SessionRefused
from profit_centres.auth.tokens import TokenError
from profit_centres.server.service import BadRequest, ReadService

log = logging.getLogger("profit_centres.server.http")

ROUTES = {  # path → (operation, integer query parameters)
    "/api/v1/whoami": ("whoami", ()),
    "/api/v1/expense-summary": ("expense_summary", ()),
    "/api/v1/exceptions": ("open_exceptions", ("limit",)),
    "/api/v1/my-pending-decisions": ("my_pending_decisions", ()),
}
SECURITY_HEADERS = [("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
                    ("Referrer-Policy", "no-referrer")]
STATUS = {200: "200 OK", 400: "400 Bad Request", 401: "401 Unauthorized", 403: "403 Forbidden",
          404: "404 Not Found", 405: "405 Method Not Allowed", 503: "503 Service Unavailable",
          500: "500 Internal Server Error"}


def bearer_token(environ) -> str | None:
    header = environ.get("HTTP_AUTHORIZATION", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or " " in token.strip():
        return None
    return token.strip()


def make_app(service: ReadService):
    def app(environ, start_response):
        def reply(code: int, body: dict, extra=()):
            data = json.dumps(body).encode("utf-8")
            headers = [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(data))),
                       *SECURITY_HEADERS, *extra]
            start_response(STATUS[code], headers)
            return [data]

        route = ROUTES.get(environ.get("PATH_INFO", ""))
        if route is None:
            return reply(404, {"error": "not_found"})
        if environ.get("REQUEST_METHOD") != "GET":
            return reply(405, {"error": "method_not_allowed"}, [("Allow", "GET")])
        token = bearer_token(environ)
        if token is None:
            return reply(401, {"error": "unauthorized"}, [("WWW-Authenticate", 'Bearer realm="profit-centres"')])
        operation, integers = route
        try:
            query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True, strict_parsing=False)
            if any(len(v) != 1 for v in query.values()):
                raise BadRequest("each query parameter may appear once")
            # isascii(): "²".isdigit() is true but int("²") raises, which would surface as a 500.
            arguments = {k: (int(v[0]) if k in integers and v[0].isascii() and v[0].isdigit() else v[0])
                         for k, v in query.items()}
            return reply(200, service.call(token, operation, arguments))
        except TokenError as error:
            log.info("token rejected: %s", error.reason)
            return reply(401, {"error": "invalid_token"},
                         [("WWW-Authenticate", 'Bearer realm="profit-centres", error="invalid_token"')])
        except AccessDenied:
            return reply(403, {"error": "forbidden"})
        except SessionRefused as error:
            log.warning("request refused: %s", error.reason)
            code = 403 if str(error) == "forbidden" else 503
            return reply(code, {"error": str(error).replace(" ", "_")})
        except BadRequest as error:
            return reply(400, {"error": "bad_request", "detail": str(error)})
        except Exception:  # never leak internals
            log.exception("unexpected error in %s", operation)
            return reply(500, {"error": "internal_error"})
    return app


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):  # the access log goes to logging, not stderr; never the token
        log.info("%s %s", self.address_string(), format % args)


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    """One thread per request. Safe: each request opens its own connection and session."""
    daemon_threads = True


def make_http_server(service: ReadService, port: int, host: str = "127.0.0.1") -> ThreadingWSGIServer:
    """The API on loopback only: no TLS here (docs/AUTH.md §6). Port 0 picks a free port."""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("the API binds to loopback only; put an approved TLS proxy in front")
    return make_server(host, port, make_app(service), server_class=ThreadingWSGIServer, handler_class=_QuietHandler)
