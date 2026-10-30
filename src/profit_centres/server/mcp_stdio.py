"""Headless MCP server over stdio (docs/AUTH.md §7). Read-only tools only.

JSON-RPC 2.0, one message per line, as the MCP stdio transport defines. Implements initialize,
ping, tools/list and tools/call. Each tool is a ReadService operation, so the API and MCP share
one authorization path.

Authentication: stdio has no HTTP headers, so the access token comes from the environment. It
is read and verified again on every tool call (a token file can be refreshed by an external
helper without restarting). No token, or a rejected one: the call fails, nothing is read.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Callable, TextIO

from profit_centres.auth.authz import AccessDenied
from profit_centres.auth.session import SessionRefused
from profit_centres.auth.tokens import TokenError
from profit_centres.server.service import BadRequest, ReadService, UnknownOperation

log = logging.getLogger("profit_centres.server.mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
SERVER_INFO = {"name": "profit-centres", "title": "Geidi Profit Centres (read-only)", "version": "0.1.0"}
INSTRUCTIONS = ("Read-only access to Profit Centres for the signed-in user. Amounts are strings in their own "
                "currency; currencies are never added together. Card activity is evidence, never expense.")


class McpServer:
    server_info = SERVER_INFO
    instructions = INSTRUCTIONS

    def __init__(self, service: ReadService, token_source: Callable[[], str | None]):
        self.service = service
        self.token_source = token_source
        for operation in service.operations.values():
            if not operation.read_only:  # defence in depth: register() already refuses these
                raise ValueError(f"{operation.name} is not read-only")

    def tools(self) -> list[dict]:
        return [{"name": op.name, "title": op.title, "description": op.description, "inputSchema": op.parameters,
                 "annotations": {"title": op.title, "readOnlyHint": True, "destructiveHint": False,
                                 "idempotentHint": True, "openWorldHint": False}}
                for op in self.service.operations.values()]

    def handle(self, message) -> dict | None:
        """One JSON-RPC message in, one response out (None for a notification)."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
        method, msg_id, params = message["method"], message.get("id"), message.get("params") or {}
        if "id" not in message:  # notification: never answered
            return None
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return _result(msg_id, {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                                    "serverInfo": self.server_info, "instructions": self.instructions})
        if method == "ping":
            return _result(msg_id, {})
        if method == "tools/list":
            return _result(msg_id, {"tools": self.tools()})
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _error(msg_id, -32602, "Invalid params")
            return self._call(msg_id, params["name"], params.get("arguments"))
        return _error(msg_id, -32601, "Method not found")

    def _call(self, msg_id, name: str, arguments) -> dict:
        if name not in self.service.operations:
            return _error(msg_id, -32602, f"Unknown tool: {name}")
        token = self.token_source()
        if not token:
            return _tool_error(msg_id, "Not signed in: no access token is configured for this MCP server.")
        try:
            result = self.service.call(token, name, arguments)
        except TokenError as error:
            log.info("token rejected: %s", error.reason)
            return _tool_error(msg_id, "Not signed in: the access token was rejected or has expired.")
        except AccessDenied:
            return _tool_error(msg_id, "Not permitted for your role.")
        except SessionRefused as error:
            log.warning("call refused: %s", error.reason)
            return _tool_error(msg_id, "Not permitted." if str(error) == "forbidden" else "Service unavailable.")
        except UnknownOperation:
            return _error(msg_id, -32602, f"Unknown tool: {name}")
        except BadRequest as error:
            return _tool_error(msg_id, f"Invalid arguments: {error}")
        except Exception:
            log.exception("unexpected error in %s", name)
            return _tool_error(msg_id, "Internal error.")
        return _result(msg_id, {"content": [{"type": "text", "text": json.dumps(result)}],
                                "structuredContent": result, "isError": False})

    def serve(self, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
        for line in stdin:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                response = _error(None, -32700, "Parse error")
            else:
                response = (_error(None, -32600, "Batching is not supported") if isinstance(message, list)
                            else self.handle(message))
            if response is not None:
                stdout.write(json.dumps(response) + "\n")
                stdout.flush()


def _result(msg_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _tool_error(msg_id, text: str) -> dict:
    return _result(msg_id, {"content": [{"type": "text", "text": text}], "isError": True})
