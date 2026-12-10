#!/usr/bin/env python3
"""MCP server exposing the E5 platform knowledge base.

All logic lives in kb_nav / kb_core (zero dependencies). This file is only the transport
wrapper, so the knowledge base stays fully usable when `mcp` is not installed - the
previous prototype buried its logic in the server and shipped it unreachable.

Transports:
  stdio            - local, spawned by the agent harness. No port, no collisions.
  streamable-http  - the hosted team service. (SSE is superseded; do not add it.)

  python3 tools/mcp_server.py                 # stdio
  python3 tools/mcp_server.py --http --port 7100
"""
from __future__ import annotations
import argparse, functools, hmac, os, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb_core as core

DESCRIPTIONS = {
 "kb_overview":
   "The L0 overview of the E5 platform: philosophy, the map of areas (workflow, workflow "
   "library, app, app library, ui-synthesizer, subsystems, communication, reporting, "
   "delivery), dependencies, the subsystem picture, which areas a kind of change touches, "
   "and how to traverse. Already injected at session start; call it again after a long "
   "conversation. Start every task here.",
 "kb_search":
   "Plain words -> where to start. Returns the likeliest components, then matching methods "
   "(each as a card: what it calls, the constants it uses, what leaves the process), config and "
   "deploy files, and page sections. Use it when you have a request but no name. A hit is a "
   "pointer, never evidence: confirm with kb_component, kb_trace or the code.",
 "kb_read":
   "One authored page under knowledge/ by path, a section at a time. Pages give purpose, "
   "ownership and rationale; counts and locations come from the graph tools.",
 "kb_component":
   "One component by name, alias or repo: every surface extracted from its code. Entry points "
   "(RPC, REST, GraphQL, Kafka listener, scheduler, task poller), RPCs served and called (with "
   "who serves them), Kafka sends and listens with the config key naming the topic and the "
   "channel that joins it to the other end, tables, config keys, deploy files, libraries, and "
   "its pages. `gaps` lists what was not indexed.",
 "kb_dependencies":
   "Build-file dependencies of a component or repo, in both directions, with versions.",
 "kb_flow":
   "One kind of task end to end, by flow, task name or fbName: the code sites that name it, in "
   "every repo, and the authored hop order. With no argument, lists the flows.",
 "kb_contract":
   "An exact identifier: an RPC (who declares, serves and calls it, and what the server method "
   "does), a message, a table (who reads and writes it), a config key (who reads it and which "
   "files set it), a topic key or channel, a library (who pins which version), or a constant.",
 "kb_freshness":
   "Per repo: the branch and commit indexed, the checkout, the newest release branch in the "
   "mirror and what QA runs. `gaps` lists every repo that is behind, every failed extractor "
   "and every page not re-read since its commit moved. Check before describing behaviour as current.",
 "kb_trace":
   "From a method (`Class#method`, a function name, optionally repo=): everything it reaches, "
   "nearest first. It follows calls inside the repo, into platform libraries, across an RPC "
   "into the method that serves it, and across a Kafka channel into the listener, down to the "
   "tables read and written. Each step has file:line, the constants and config keys it uses, "
   "and the calls that could not be resolved.",
 "kb_impact":
   "The reverse of kb_trace: everything that reaches a method, an RPC or a table, across repos. "
   "Use it for a blast radius.",
}

def _server(name: str):
    """mcp 2.x renamed FastMCP to MCPServer and changed how the port is set.
    Support both rather than pinning to the old API."""
    try:
        from mcp.server.mcpserver import MCPServer          # mcp >= 2
        return MCPServer(name), 2
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP              # mcp 1.x
        return FastMCP(name), 1
    except ImportError as e:
        # Exit NON-ZERO. Exiting 0 made a dead transport look like a clean shutdown, so
        # Claude Code showed no tools and no error.
        raise SystemExit(
            "ERROR: the `mcp` package is required for the MCP transport.\n"
            "  pip install -r tools/requirements-mcp.txt\n"
            "The knowledge base itself needs no dependencies - use tools/query.py or\n"
            "import tools/kb_core.py directly if you only need the data."
        ) from e

def build():
    app, _api = _server("e5-platform-kb")
    import kb_nav as nav

    # Every tool re-checks the facts on disk before answering, so a long-lived server
    # never answers from facts it read before the last sync.
    _tool = app.tool

    def tool(*a, **kw):
        def deco(fn):
            @functools.wraps(fn)
            def guarded(*args, **kwargs):
                core.refresh_if_stale()
                return fn(*args, **kwargs)
            return _tool(*a, **kw)(guarded)
        return deco

    @tool(description=DESCRIPTIONS["kb_overview"])
    def kb_overview() -> dict:
        return nav.overview()

    # The graph tools (query/kb_nav.py over graph/platform.db). Every answer is cut to a token
    # budget: `next_page` continues it, `gaps` says what it does not cover.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from query import kb_nav as q

    @tool(description=DESCRIPTIONS["kb_search"])
    def kb_search(query: str, kinds: list[str] | None = None, page: int | None = None) -> dict:
        return q.search(query, kinds, page)

    @tool(description=DESCRIPTIONS["kb_read"])
    def kb_read(path: str, page: int | None = None) -> dict:
        return q.read(path, page)

    @tool(description=DESCRIPTIONS["kb_component"])
    def kb_component(name: str, page: int | None = None) -> dict:
        return q.component(name, page)

    @tool(description=DESCRIPTIONS["kb_dependencies"])
    def kb_dependencies(name: str) -> dict:
        return nav.dependencies(name)

    @tool(description=DESCRIPTIONS["kb_flow"])
    def kb_flow(name: str | None = None, page: int | None = None) -> dict:
        return q.flow(name, page)

    @tool(description=DESCRIPTIONS["kb_contract"])
    def kb_contract(identifier: str, page: int | None = None) -> dict:
        return q.contract(identifier, page)

    @tool(description=DESCRIPTIONS["kb_freshness"])
    def kb_freshness(page: int | None = None) -> dict:
        return q.freshness(None, page)

    @tool(description=DESCRIPTIONS["kb_trace"])
    def kb_trace(name: str, repo: str | None = None, depth: int = 4, page: int | None = None) -> dict:
        return q.trace(name, repo, depth, "out", page)

    @tool(description=DESCRIPTIONS["kb_impact"])
    def kb_impact(name: str, repo: str | None = None, depth: int = 4, page: int | None = None) -> dict:
        return q.impact(name, repo, depth, page)

    return app


# --------------------------------------------------------------------------- auth
TOKEN_ENV = "E5_MCP_TOKEN"


class BearerAuth:
    """Plain ASGI bearer-token gate in front of the MCP transport.

    stdio needs none of this: the transport IS the trust boundary, because the process
    is spawned by the agent on the user's own machine. HTTP has no such boundary. The
    server previously bound a port and answered every caller, which is survivable on
    localhost and not survivable the moment it moves to a shared host - which is
    exactly what the hosted deployment does.

    Written against the raw ASGI interface rather than a Starlette middleware class so
    it does not move when the MCP SDK changes its web framework, which it already did
    once between 1.x and 2.x.
    """

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope.get("path", "").rstrip("/").endswith("/healthz"):
            return await self.app(scope, receive, send)
        header = ""
        for k, v in scope.get("headers") or []:
            if k == b"authorization":
                header = v.decode("latin-1")
                break
        got = header[7:].strip() if header[:7].lower() == "bearer " else ""
        # constant-time: a token check that returns early leaks the token by timing
        if not (got and hmac.compare_digest(got, self.token)):
            body = b'{"error":"unauthorized"}'
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"www-authenticate", b"Bearer"),
                                    (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})
        await self.app(scope, receive, send)


def serve_http(app, host: str, port: int) -> int:
    """Serve Streamable HTTP, authenticated. Refuses rather than serving open."""
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print(f"refusing to serve HTTP with no ${TOKEN_ENV} set.\n"
              f"  An unauthenticated MCP endpoint hands the whole knowledge base, and\n"
              f"  the shape of the platform, to anyone who can reach the port.\n\n"
              f"  export {TOKEN_ENV}=\"$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')\"",
              file=sys.stderr)
        return 2
    if len(token) < 16:
        print(f"${TOKEN_ENV} is {len(token)} characters; use at least 16.", file=sys.stderr)
        return 2
    if not hasattr(app, "streamable_http_app"):
        print("this MCP SDK exposes no ASGI app, so the auth gate cannot be installed.\n"
              "  Serving HTTP unauthenticated is not offered. Use stdio, or upgrade mcp.",
              file=sys.stderr)
        return 2
    import uvicorn
    inner = app.streamable_http_app(host=host)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"  listening on {host}:{port} - reachable beyond this machine. "
              f"Bearer token required.", file=sys.stderr)
    uvicorn.run(BearerAuth(inner, token), host=host, port=port, log_level="info")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    ap.add_argument("--port", type=int, default=7100)
    # Default stays loopback. A container must opt in explicitly with --host 0.0.0.0,
    # so "reachable from the network" is never something that happens by accident.
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--selftest", action="store_true",
                    help="exercise every tool through kb_nav without needing `mcp`")
    a = ap.parse_args()

    if a.selftest:
        import kb_nav as nav
        checks = [("kb_overview", nav.overview),
                  ("kb_read", lambda: nav.read("subsystems/README.md")),
                  ("kb_component", lambda: nav.component("DSS")),
                  ("kb_dependencies", lambda: nav.dependencies("platform-core")),
                  ("kb_flow", lambda: nav.flow("DEPLOYMENT_ACTION")),
                  ("kb_contract", lambda: nav.contract("UpdateFbWorkerPodDetails")),
                  ("kb_freshness", nav.freshness),
                  ("kb_trace", lambda: nav.trace("WorkflowManagerTaskHandler#pollForTask",
                                                 depth=1))]
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from query import kb_nav as q                 # the graph tools (need graph/platform.db)
        checks = [c for c in checks if c[0] in ("kb_overview", "kb_dependencies")] + [
            ("kb_read", lambda: q.read("subsystems/README.md")),
            ("kb_component", lambda: q.component("workflow-manager")),
            ("kb_flow", lambda: q.flow("DEPLOYMENT_ACTION")),
            ("kb_contract", lambda: q.contract("UpdateFbWorkerPodDetails")),
            ("kb_freshness", q.freshness),
            ("kb_trace", lambda: q.trace("WorkflowManagerTaskHandler#pollForTask", depth=1)),
            ("kb_impact", lambda: q.impact("deployment")),
            ("kb_search", lambda: q.search("scale an app worker"))]
        total = 0
        for name, fn in checks:
            r = fn(); t = core.est_tokens(r); total += t
            print(f"  {name:16} {'ok ' if r.get('ok', True) else 'ERR'}  est_tokens={t:6}")
        print(f"\n  {len(checks)} tools, {total} tokens if every one were called once.")
        return 0

    app = build()
    if a.http:
        return serve_http(app, a.host, a.port)
    app.run(transport="stdio")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
