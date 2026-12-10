"""What an agent can ask the knowledge base. Every answer comes from the graph store.

Each tool returns `{ok, ..., items, next_page, gaps}`:
  * `items` is cut to a token budget; `next_page` continues it, so no answer is unbounded
  * `gaps` says what this answer does NOT cover: unresolved calls, RPCs with no indexed
    server, components with no extracted facts. Read those in the code or waive them.
Lookups are by exact name (no fuzzy match); `search` is the tool for plain words.
"""
from __future__ import annotations
import os
import collections, functools, json, re
from harness import repo as R
from harness.store import Store
from harness.model import nid

BUDGET_CHARS = 14000            # about 3,500 tokens per page
# a call that leaves the process: receiver type -> what it is. Extended by extract sinks.
EFFECT_TYPES = {"KafkaOutboundEndpoint": "kafka-send", "KafkaTemplate": "kafka-send",
                "KafkaProducer": "kafka-send", "TaskProcessor": "task-sdk",
                "TaskProducerService": "task-sdk", "RestTemplate": "http", "WebClient": "http",
                "HttpClient": "http", "OkHttpClient": "http", "requests": "http",
                "Session": "db", "EntityManager": "db", "JdbcTemplate": "db"}


@functools.lru_cache(maxsize=1)
def store() -> Store:
    return Store(R.DB)


def _at(row: dict) -> str | None:
    return f"{row['repo']}:{row['path']}:{row['line']}" if row.get("path") else None


def _ats(it):
    """Every location string in an item (`at`, `sites`), with a setter for each."""
    if isinstance(it, dict):
        for k, v in it.items():
            if k in ("at", "set_at") and isinstance(v, str):
                yield it, k, v
            elif k == "sites" and isinstance(v, list):
                for i, x in enumerate(v):
                    if isinstance(x, str):
                        yield v, i, x
            else:
                yield from _ats(v)
    elif isinstance(it, list):
        for x in it:
            yield from _ats(x)


def _paged(head: dict, items: list, page, gaps: list | None = None) -> dict:
    start = int(page or 0)
    out, size = [], 0
    for it in items[start:]:
        n = len(json.dumps(it, default=str))
        if out and size + n > BUDGET_CHARS:
            break
        out.append(it); size += n
    nxt = start + len(out)
    out = json.loads(json.dumps(out, default=str))          # a copy: the prefix is cut from this page only
    ats = list(_ats(out))
    prefix = os.path.commonprefix([a for _, _, a in ats]) if len(ats) > 3 else ""
    prefix = prefix[:prefix.rfind("/") + 1]
    if len(prefix) > 12:                                     # said once instead of on every line
        for box, k, a in ats:
            box[k] = a[len(prefix):]
        head = {**head, "at_prefix": prefix}
    return {"ok": True, **head, "items": out, "total_items": len(items),
            "next_page": nxt if nxt < len(items) else None, "gaps": gaps or []}


def _channel(topic_key_id: str) -> dict:
    """The channel a topic key belongs to, and the other ends of it."""
    s = store()
    ch = s.into(topic_key_id, "CONTAINS")
    if not ch:
        return {"channel": None, "note": "this key is in no channel (catalog/channels.yaml): the other end is not known"}
    cid = ch[0]["src"]
    ends = [{"component": (s.node(e["dst"]) or {}).get("component"), "key": e["dst"].split(":", 2)[2],
             "role": e["props"].get("role")} for e in s.out(cid, "CONTAINS") if e["dst"] != topic_key_id]
    return {"channel": cid.split(":", 2)[2], "other_ends": ends}


def _async_sites(mid: str) -> list[dict]:
    s, out = store(), []
    for kind in ("PRODUCES", "CONSUMES"):
        for e in s.out(mid, kind):
            k = s.node(e["dst"]) or {"props": {}}
            out.append({"effect": kind.lower(), "topic_key": e["dst"].split(":", 2)[2], "line": e["line"],
                        "api": e["props"].get("api"), "key_source": e["props"].get("source"),
                        **({"set_from": k["props"]["set_from"]} if k["props"].get("set_from") else {}),
                        **({"key_note": e["props"]["note"]} if e["props"].get("note") else {}),
                        **_channel(e["dst"])})
    return out


_NOISE = {"String", "List", "Map", "Set", "Optional", "Logger", "Objects", "Arrays", "Collections", "StringBuilder",
          "Integer", "Long", "Boolean", "Object", "Class", "Thread", "System", "Math", "Instant", "Duration",
          "Stream", "Collectors", "ArrayList", "HashMap", "Exception", "Throwable", "builtins", "LoggerUtil"}


def _unresolved(m: dict) -> list[str]:
    """Calls the call graph could not tie to a method. Measured 2026-12-06: most are JDK, builder and
    config-getter calls, at most 1.4% of call sites could be platform methods. They are still shown,
    because a getter's name is often the config key that matters (dropping them lost 7 facts)."""
    return sorted({u[0] for u in m["props"].get("unresolved") or []})


def _tables(mid: str) -> list[dict]:
    return [{"effect": e["kind"].lower(), "table": e["dst"].split(":", 2)[2], "line": e["line"]}
            for e in store().q("select * from edge where src=? and kind in ('READS','WRITES') order by line", mid)]


def _tasks(mid: str) -> list[dict]:
    """Tasks this method sends or handles, by type, name or command, and who is at the other end."""
    out = []
    for e in store().q("select * from edge where src=? and kind in ('SENDS_TASK','HANDLES_TASK') order by line", mid):
        v, other = e["dst"].split(":", 2)[2], "HANDLES_TASK" if e["kind"] == "SENDS_TASK" else "SENDS_TASK"
        it = {"effect": e["kind"].lower(), e["props"]["field"]: v, "line": e["line"]}
        if v == "dynamic":
            it["expr"] = e["props"].get("expr")
        elif e["props"]["field"] != "command":          # every service handles TaskComplete; not worth listing
            ends = store().q("select distinct n.component c from edge e join node n on n.id=e.src "
                             "where e.kind=? and e.dst=?", other, e["dst"])
            it["handled_by" if other == "HANDLES_TASK" else "sent_by"] = sorted(x["c"] for x in ends if x["c"]) or "no indexed site"
        out.append(it)
    return out


def _card(m: dict, full: bool = True) -> dict:
    """A method in a few lines: what it calls, which names it uses, what leaves the process."""
    s, mid = store(), m["id"]
    calls = list(dict.fromkeys(f"{e['dst'].split(':', 2)[2].rsplit('.', 1)[-1]} ({e['line']})"
                               for e in sorted(s.out(mid, "CALLS"), key=lambda e: e["line"] or 0)))
    ext = sorted({n for n, _ in m["props"].get("ext") or [] if n.split(".")[0] not in _NOISE and "." in n})
    un = _unresolved(m)
    uses = [u["dst"].split(":", 2)[2] for u in s.out(mid, "USES")]
    eff = _async_sites(mid) + [{"effect": "calls_rpc", "rpc": e["dst"].split(":", 2)[2], "line": e["line"]}
                               for e in s.out(mid, "CALLS_RPC")] + _tables(mid)
    cfg = [e["dst"].split(":", 2)[2] for e in s.out(mid, "READS_CONFIG")]
    card = {"method": m["name"], "component": m["component"], "at": _at(m)}
    for k, v, cap in (("calls", calls, 20), ("external_calls", ext, 16), ("unresolved_calls", un, 12),
                      ("uses", uses, 20 if full else 8), ("reads_config", cfg, 8), ("effects", eff, 8)):
        if v:
            card[k] = v[:cap]
    return card


# ------------------------------------------------------------------------- resolve names
def _component(name: str) -> dict | None:
    key = name.strip().lower()
    n = store().node(f"Component::{key}")
    if n:
        return n
    for c in store().nodes(kind="Component"):          # a repo id is accepted for its component
        if c["props"].get("repo") == key:
            return c
    return None


def _methods(name: str, repo: str | None = None) -> list[dict]:
    """`Class#method`, `Class.method`, a fully qualified name, or a bare function name."""
    raw = name.strip().split("(")[0]
    raw = re.sub(r"@\d+$", "", raw)
    owner, _, meth = raw.replace("::", "#").rpartition("#")
    if not owner and "." in raw:
        owner, _, meth = raw.rpartition(".")
    if not owner and ":" in raw:
        owner, _, meth = raw.rpartition(":")
    rows = store().q("select * from node where kind='Method' and json_extract(props,'$.simple')=?"
                     + (" and repo=?" if repo else ""), *([meth, repo] if repo else [meth]))
    if owner:
        tail = owner.rsplit(".", 1)[-1].rsplit(":", 1)[-1].rsplit("/", 1)[-1]
        exact = [r for r in rows if r["props"].get("owner") == owner]
        rows = exact or [r for r in rows
                         if re.split(r"[.:]", r["props"].get("owner", ""))[-1] == tail]
    return [r for r in rows if not R.is_test(r["path"] or "")]


def _documents(comp: str) -> list[str]:
    return sorted(p.relative_to(R.KNOWLEDGE).as_posix() for p in R.KNOWLEDGE.rglob("*.md")
                  if p.name != "README.md" and (p.stem == comp or p.stem.startswith(comp + "-")))


# ------------------------------------------------------------------------------ component
def component(name: str, page=None) -> dict:
    c = _component(name)
    if not c:
        return {"ok": False, "error": f"no component {name!r}",
                "components": sorted(n["name"] for n in store().nodes(kind="Component"))}
    s, comp, repo = store(), c["name"], c["props"].get("repo")
    items: list[dict] = []
    add = lambda section, **kw: items.append({"section": section, **kw})
    if repo:
        for e in s.q("select * from node where kind='EntryPoint' and repo=? and component=? order by path, line", repo, comp):
            if e["props"].get("mechanism") == "grpc":   # listed once, under serves_rpc
                continue
            add("entry_point", name=e["name"], at=_at(e), **{k: v for k, v in e["props"].items() if k in ("mechanism", "op", "annotation", "args") and v})
        mine = "select e.*, n.component c from edge e join node n on n.id=e.src where e.kind=? and e.repo=? and n.component=?"
        served = collections.defaultdict(list)
        for e in s.q(mine + " order by e.path, e.line", "SERVES", repo, comp):
            svc, rpc = e["dst"].split(":", 2)[2].split(".", 1)
            served[(svc, e["path"])].append(f"{rpc}:{e['line']}")
        for (svc, path), rpcs in sorted(served.items()):
            for i in range(0, len(rpcs), 70):
                add("serves_rpc", service=svc, impl=f"{repo}:{path}", rpcs=rpcs[i:i + 70],
                    note="rpc:line in impl; `contract Service.Rpc` shows callers and what the server does")
        calls = collections.defaultdict(list)
        for e in s.q(mine + " order by e.dst, e.line", "CALLS_RPC", repo, comp):
            calls[e["dst"]].append(_at(e))
        for rpc, sites in sorted(calls.items()):
            servers = sorted({x["repo"] for x in s.into(rpc, "SERVES")})
            add("calls_rpc", rpc=rpc.split(":", 2)[2], sites=sites, served_by=servers or "no indexed server")
        for kind in ("PRODUCES", "CONSUMES"):
            grouped = collections.defaultdict(list)
            for e in s.q(mine + " order by e.dst, e.line", kind, repo, comp):
                grouped[e["dst"]].append(e)
            for key, es in sorted(grouped.items()):
                k = s.node(key) or {"props": {}}
                add("kafka_" + kind.lower(), topic_key=key.split(":", 2)[2], key_source=es[0]["props"].get("source"),
                    api=sorted({e["props"].get("api") for e in es}), sites=[_at(e) for e in es][:14],
                    **({"set_from": k["props"]["set_from"], "set_at": k["props"].get("set_at")} if k["props"].get("set_from") else {}),
                    **({"default": k["props"]["default"]} if k["props"].get("default") else {}),
                    **({"key_note": es[0]["props"]["note"]} if es[0]["props"].get("note") else {}), **_channel(key))
        for kind in ("SENDS_TASK", "HANDLES_TASK"):
            grouped = collections.defaultdict(list)
            for e in s.q(mine + " order by e.dst, e.line", kind, repo, comp):
                grouped[(e["props"]["field"], e["dst"])].append(e)
            other = "HANDLES_TASK" if kind == "SENDS_TASK" else "SENDS_TASK"
            for (field, dst), es in sorted(grouped.items()):
                ends = sorted({x["c"] for x in s.q("select distinct n.component c from edge e join node n on n.id=e.src "
                                                   "where e.kind=? and e.dst=?", other, dst) if x["c"]})
                add(kind.lower(), **{field: dst.split(":", 2)[2]},
                    sites=[f"{_at(e)} in {e['src'].split(':', 2)[2].rsplit('.', 1)[-1]}" for e in es][:10],
                    **({} if field == "command" or dst.endswith(":dynamic") else
                       {"handled_by" if kind == "SENDS_TASK" else "sent_by": ends or "no indexed site"}))
        sinks = collections.defaultdict(list)
        for m in s.q("select * from node where kind='Method' and repo=? and component=?", repo, comp):
            for nm, line in m["props"].get("ext") or []:
                kind = EFFECT_TYPES.get(nm.rsplit(".", 1)[0].rsplit(".", 1)[-1])
                if kind:
                    sinks[(kind, nm)].append(f"{repo}:{m['path']}:{line}")
        for (kind, nm), sites in sorted(sinks.items()):
            add("outbound", kind=kind, call=nm, sites=sites[:12], more=max(0, len(sites) - 12))
        for n in s.q("select * from node where kind='Constant' and repo=? and component=? and surface='declared' order by path, line", repo, comp):
            add(n["props"].get("what", "fact"), value=n["props"].get("value"), at=_at(n),
                **{k: v for k, v in n["props"].items() if k in ("selector", "dispatch_method", "context", "role")})
        protos = collections.defaultdict(list)
        for e in s.q("select * from edge where kind='DECLARES' and repo=? and dst like 'Rpc::%' order by dst", repo):
            protos[(e["dst"].split(":", 2)[2].split(".", 1)[0], e["path"])].append(e["dst"].split(".", 1)[1])
        for (svc, path), rpcs in sorted(protos.items()):
            here = any(k[0] == svc for k in served)
            add("declares_proto", service=svc, proto=f"{repo}:{path}", rpc_count=len(rpcs),
                served_here=here, **({"rpcs": rpcs} if len(rpcs) <= 12 else
                                     {"note": "a copy of another service's proto" if not here else "see serves_rpc"}))
        for e in s.q("select * from edge where kind='DECLARES' and repo=? and dst like 'Table::%' and coalesce(json_extract(props,'$.op'),'create')='create' order by dst", repo):
            add("table", name=e["dst"].split(":", 2)[2], at=_at(e), columns=e["props"].get("column_count"))
        for e in s.q("select * from edge where kind='DEPENDS_ON' and repo=? order by dst", repo):
            add("depends_on", library=e["dst"].split(":", 2)[2], version=e["props"].get("version"))
        for e in s.q("select * from edge where kind='DECLARES' and repo=? and dst like 'Library::%'", repo):
            add("publishes", library=e["dst"].split(":", 2)[2], version=e["props"].get("version"))
        reads = collections.defaultdict(list)
        for e in s.q(mine + " order by e.dst, e.line", "READS_CONFIG", repo, comp):
            reads[e["dst"].split(":", 2)[2]].append(f"{_at(e)} in {e['src'].split(':', 2)[2].rsplit('.', 1)[-1]}")
        for k in s.q("select * from node where kind='ConfigKey' and repo=? order by name", repo):
            p = k["props"]
            add("config_key", name=k["name"], at=_at(k),
                **({"read_by": [p["read_by"], *p.get("also_read_by", [])], "expr": p.get("expr")} if p.get("via") == "@Value"
                   else {"declared_in": p.get("declared_in")}),
                **({"read_at": reads.pop(k["name"])} if k["name"] in reads else {}))
        for key, sites in sorted(reads.items()):
            add("config_key", name=key, read_at=sites, note="read in code; not found in a deploy config of this repo")
        for d in s.q("select * from node where kind='DeployUnit' and repo=?", repo):
            add("deploy_unit", name=d["name"], at=_at(d), **d["props"])
    for d in _documents(comp):
        add("document", path=d, note="authored page: purpose and rationale; facts above win on conflict")
    gaps = []
    if c["props"]["coverage"] != "indexed":
        gaps.append({"gap": "coverage", "detail": f"{comp}: {c['props']['coverage']}. An empty list here "
                     "means NOT EXTRACTED, not absent in the code."})
    if repo:
        un = s.q("select sum(json_array_length(props,'$.unresolved')) n, count(*) m from node where kind='Method' and repo=? and component=?", repo, comp)[0]
        if un["n"]:
            gaps.append({"gap": "unresolved_calls", "detail": f"{un['n']} call sites in {un['m']} methods "
                         "have a receiver whose type could not be resolved; they are not followed."})
        failed = [r for r in s.runs() if r["repo"] == repo and r["status"] != "ok"]
        for f in failed:
            gaps.append({"gap": "extractor_failed", "detail": f"{f['surface']}: {f['detail'][:200]}"})
    head = {"component": comp, "repo": repo, "commit": (R.commit(repo) or "")[:10] if repo else None,
            **{k: c["props"].get(k) for k in ("system", "kind", "coverage", "worker_mode", "role")}}
    return _paged(head, items, page, gaps)


# ---------------------------------------------------------------------------------- trace
def _effects(m: dict) -> list[dict]:
    out = []
    for nm, line in m["props"].get("ext") or []:
        kind = EFFECT_TYPES.get(nm.rsplit(".", 1)[0].rsplit(".", 1)[-1])
        if kind:
            out.append({"effect": kind, "call": nm, "line": line})
    return out


def trace(name: str, repo: str | None = None, depth: int = 4, direction: str = "out", page=None) -> dict:
    """From a method: what it reaches. Follows calls inside the repo, into platform libraries,
    and across an RPC into the method that serves it, and on from there."""
    if direction == "in":
        return impact(name, repo=repo, depth=depth, page=page)
    roots = _methods(name, repo)
    if not roots:
        return {"ok": False, "error": f"no method {name!r}" + (f" in {repo}" if repo else ""),
                "hint": "use Class#method or a function name; `search` finds names from plain words"}
    s, steps, seen, gaps = store(), [], set(), []

    short = lambda n: n.split("#")[0].rsplit(".", 1)[-1] + "#" + n.split("#")[1] if "#" in n else n.rsplit(".", 1)[-1]

    def walk(mid: str, d: int, via: str, parent: str = "") -> bool:
        """Returns whether this subtree does anything that leaves the process."""
        m = s.node(mid)
        if not m:
            return False
        if mid in seen:
            return True
        seen.add(mid)
        step = {"depth": d, "method": short(m["name"]), "at": _at(m), "from": parent, "via": via}
        if not d:
            step["method"] = m["name"]; del step["from"]
        pos = len(steps)
        steps.append(step)
        interesting = False
        eff = _effects(m)
        rpcs = s.out(mid, "CALLS_RPC")
        asy = _async_sites(mid) + _tables(mid) + _tasks(mid)
        if eff or asy:
            step["effects"] = asy + [x for x in eff if not (asy and x["effect"] == "kafka-send")]
            interesting = True
        uses = s.q("select dst, line, props from edge where src=? and kind='USES' order by line", mid)
        named = [f"{u['dst'].split(':', 2)[2]}={u['props']['value']!r}" if u["props"].get("value") is not None
                 and u["props"]["what"] == "constant" else u["dst"].split(":", 2)[2] for u in uses]
        if named:
            step["uses"] = named[:24]
        cfg = [f"{e['dst'].split(':', 2)[2]} (line {e['line']})" for e in s.out(mid, "READS_CONFIG")]
        if cfg:
            step["reads_config"] = cfg; interesting = True
        ext = sorted({n for n, _ in m["props"].get("ext") or [] if n.split(".")[0] not in _NOISE and "." in n})
        if ext:
            step["external_calls"] = ext[:14]
        if _unresolved(m):
            step["unresolved_calls"] = _unresolved(m)[:12]
        for e in rpcs:
            interesting = True
            rpc = e["dst"].split(":", 2)[2]
            servers = s.into(e["dst"], "SERVES")
            if not servers:
                step.setdefault("calls_rpc", []).append({"rpc": rpc, "line": e["line"], "server": "no indexed server"})
                gaps.append({"gap": "unserved_rpc", "detail": f"{rpc} called at {_at(e)}: no indexed repo serves it"})
                continue
            step.setdefault("calls_rpc", []).append(
                {"rpc": rpc, "line": e["line"], "served_by": sorted({x["repo"] for x in servers})})
            if d < depth:
                for sv in servers:
                    walk(sv["src"], d + 1, f"rpc {rpc} (line {e['line']})", step["method"])
        if d < depth:                                   # across Kafka: into whoever consumes the channel
            for a in asy:
                if a["effect"] != "produces" or not a.get("channel"):
                    continue
                for end in a["other_ends"]:
                    if end["role"] != "consumer":
                        continue
                    for c in s.q("select e.src from edge e join node n on n.id=e.dst where e.kind='CONSUMES' and n.name=? "
                                 "and n.component=?", end["key"], end["component"]):
                        walk(c["src"], d + 1, f"kafka channel {a['channel']} (line {a['line']})", step["method"])
        if d < depth:                                   # across a task: into whoever handles its type or name
            for a in asy:
                v = a.get("type") or a.get("name")
                if a["effect"] != "sends_task" or not v or v == "dynamic":
                    continue
                hs = s.q("select distinct src from edge where kind='HANDLES_TASK' and dst=?", nid("TaskType", "", v))
                for h in hs[:4]:                        # ponytail: first four handlers; `flow <value>` lists all
                    walk(h["src"], d + 1, f"task {v} (line {a['line']})", step["method"])
        skipped = []
        if d < depth:
            for e in s.out(mid, "CALLS"):
                lib = e["props"].get("via") == "library"
                before = len(steps)
                hit = walk(e["dst"], d + 1, f"{'library ' if lib else ''}call (line {e['line']})", step["method"])
                if hit or lib or d < 2:                 # keep the handler's own structure, two levels
                    interesting = interesting or hit or lib
                else:                                   # a pure in-process helper: name it, drop its subtree
                    del steps[before:]
                    skipped.append(e["dst"].split(":", 2)[2].rsplit(".", 1)[-1])
        elif s.out(mid, "CALLS"):
            step["deeper"] = "depth limit reached; trace this method to continue"
        if skipped:
            step["also_calls"] = sorted(set(skipped))[:12]
        return interesting or pos == 0

    for r in roots[:4]:
        walk(r["id"], 0, "root")
    if len(roots) > 1:
        gaps.append({"gap": "ambiguous_name", "detail": f"{name!r} matches {len(roots)} methods: "
                     + ", ".join(f"{r['repo']}:{r['name']}" for r in roots[:8]) + ". Pass repo= to pick one."})
    steps.sort(key=lambda x: x["depth"])                # nearest first (stable: call order is kept inside a level)
    return _paged({"direction": "out", "depth": depth, "order": "nearest first; `from` names the caller",
                   "roots": [f"{r['repo']}:{r['name']}" for r in roots[:4]]}, steps, page, gaps)


# --------------------------------------------------------------------------------- impact
def _rpc(name: str) -> list[dict]:
    key = name.strip()
    rows = store().nodes(kind="Rpc")
    hit = [r for r in rows if r["name"].lower() == key.lower()]
    return hit or [r for r in rows if r["name"].split(".", 1)[-1].lower() == key.split(".")[-1].lower()
                   and "#" not in key]


def impact(name: str, repo: str | None = None, depth: int = 4, page=None) -> dict:
    """Reverse: everything that reaches a method, an RPC or a table."""
    s, items, gaps = store(), [], []
    rpcs = _rpc(name) if "#" not in name else []
    table = s.node(f"Table::{name.strip()}")
    if rpcs:
        for r in rpcs:
            for e in s.into(r["id"], "SERVES"):
                items.append({"relation": "served_by", "rpc": r["name"], "repo": e["repo"], "at": _at(e),
                              "method": e["src"].split(":", 2)[2]})
            for e in s.into(r["id"], "CALLS_RPC"):
                items.append({"relation": "called_by", "rpc": r["name"], "repo": e["repo"], "at": _at(e),
                              "method": e["src"].split(":", 2)[2]})
            if not r["props"].get("served"):
                gaps.append({"gap": "unserved_rpc", "detail": f"{r['name']}: no indexed repo serves it"})
        return _paged({"subject": name, "kind": "Rpc"}, items, page, gaps)
    if table:
        for e in s.into(table["id"]):
            items.append({"relation": e["kind"].lower(), "repo": e["repo"], "at": _at(e),
                          "by": e["src"].split(":", 2)[2], **{k: e["props"][k] for k in ("op", "column", "via") if k in e["props"]}})
        return _paged({"subject": name, "kind": "Table"}, items, page, gaps)
    roots = _methods(name, repo)
    if not roots:
        return {"ok": False, "error": f"no RPC, table or method named {name!r}"}
    seen = set()

    def up(mid: str, d: int):
        if mid in seen or d > depth:
            return
        seen.add(mid)
        for e in s.into(mid, "CALLS"):
            items.append({"depth": d, "relation": "called_by", "method": e["src"].split(":", 2)[2],
                          "repo": e["repo"], "at": _at(e)})
            up(e["src"], d + 1)
        for e in s.into(mid, "ENTERS"):
            items.append({"depth": d, "relation": "entry_point", "name": e["src"].split(":", 2)[2], "at": _at(e)})
        for e in s.out(mid, "SERVES"):                  # this method serves an RPC: who calls the RPC?
            for c in s.into(e["dst"], "CALLS_RPC"):
                items.append({"depth": d, "relation": "called_over_rpc", "rpc": e["dst"].split(":", 2)[2],
                              "method": c["src"].split(":", 2)[2], "repo": c["repo"], "at": _at(c)})
                up(c["src"], d + 1)
    for r in roots[:4]:
        up(r["id"], 1)
    return _paged({"subject": name, "kind": "Method", "roots": [f"{r['repo']}:{r['name']}" for r in roots[:4]]},
                  items, page, gaps)


# ------------------------------------------------------------------------------- contract
def contract(identifier: str, page=None) -> dict:
    """An RPC, message, table, config key or library, by exact name: where it is declared,
    who serves it, who calls or uses it."""
    s, key, items, gaps = store(), identifier.strip(), [], []
    for r in _rpc(key):
        for rel, kind in (("declared_in", "DECLARES"), ("served_by", "SERVES"), ("called_by", "CALLS_RPC")):
            for e in s.into(r["id"], kind):
                items.append({"kind": "Rpc", "name": r["name"], "relation": rel, "repo": e["repo"], "at": _at(e),
                              **({"request": e["props"].get("request"), "response": e["props"].get("response")}
                                 if kind == "DECLARES" else {"method": e["src"].split(":", 2)[2]})})
        if not r["props"].get("served"):
            gaps.append({"gap": "unserved_rpc", "detail": f"{r['name']}: no indexed repo serves it"})
        for e in s.into(r["id"], "SERVES")[:2]:         # what the server does with it, a few levels down
            m = s.node(e["src"])
            if m:
                sub = trace(m["name"], repo=m["repo"], depth=3)
                for st in sub.get("items", [])[:40]:
                    items.append({"kind": "Rpc", "name": r["name"], "relation": "server_does", **st})
    for kind in ("Message", "ConfigKey"):
        for n in s.q("select * from node where kind=? and (name=? or name like ?)", kind, key, f"%.{key}"):
            items.append({"kind": n["props"].get("declared_kind", kind), "name": n["name"], "relation": "declared_in",
                          "repo": n["repo"], "at": _at(n),
                          **{k: n["props"][k] for k in ("fields", "values", "declared_in", "binding") if k in n["props"]}})
    for g in ("Table", "Library"):
        n = s.node(f"{g}::{key}")
        if n:
            for e in s.into(n["id"]):
                items.append({"kind": g, "name": key, "relation": e["kind"].lower(), "repo": e["repo"], "at": _at(e),
                              **{k: v for k, v in e["props"].items() if k in ("version", "op", "column", "columns")}})
    for k in s.q("select * from node where kind='TopicKey' and (name=? or json_extract(props,'$.set_from')=?)", key, key):
        for kind in ("PRODUCES", "CONSUMES"):
            for e in s.into(k["id"], kind):
                items.append({"kind": "TopicKey", "name": k["name"], "relation": kind.lower() + "_at", "repo": e["repo"],
                              "component": k["component"], "at": _at(e), "api": e["props"].get("api"), **_channel(k["id"])})
    ch = s.node(f"Channel::{key}")
    if ch:
        for e in s.out(ch["id"], "CONTAINS"):
            k = s.node(e["dst"]) or {}
            items.append({"kind": "Channel", "name": key, "relation": e["props"].get("role") or "member",
                          "component": k.get("component"), "topic_key": e["dst"].split(":", 2)[2], "at": _at(e),
                          "purpose": ch["props"].get("purpose")})
    for u in _uses(key)[:120]:
        items.append({"kind": "Identifier", "name": key, "relation": "used_at", **u})
    if not items:
        return {"ok": False, "error": f"nothing extracted is named {key!r}",
                "hint": "names are exact; `search` finds names from plain words"}
    return _paged({"identifier": key}, items, page, gaps)


# ----------------------------------------------------------------------------------- read
def _generated(stem: str) -> dict | None:
    """Counts taken from the graph, shown above a component's authored page. Pages are written
    by hand and go stale (2026-12-06: one said 93 RPCs where the code had 140); these do not."""
    c = _component(stem)
    if not c:
        return None
    s, name, repo = store(), c["name"], c["props"].get("repo")
    n = lambda sql, *a: s.q(sql, *a)[0]["n"]
    edge = "select count(distinct e.dst) n from edge e join node m on m.id=e.src where e.kind=? and m.component=?"
    run = s.q("select commit_ c from run where repo=? and status='ok' limit 1", repo) if repo else []
    return {"section": "from the code (generated at the last sync)",
            "rule": "where the page below disagrees with these numbers or with kb_component, the page is out of date",
            "indexed_commit": (run[0].get("c") or run[0].get("commit") or "")[:10] if run else None,
            "entry_points": n("select count(*) n from node where kind='EntryPoint' and component=?", name),
            "rpcs_served": n(edge, "SERVES", name), "rpcs_called": n(edge, "CALLS_RPC", name),
            "kafka_send_sites": n("select count(*) n from edge e join node m on m.id=e.src where e.kind='PRODUCES' and m.component=?", name),
            "kafka_listen_sites": n("select count(*) n from edge e join node m on m.id=e.src where e.kind='CONSUMES' and m.component=?", name),
            "tables_read_or_written": n("select count(distinct e.dst) n from edge e join node m on m.id=e.src "
                                        "where e.kind in ('READS','WRITES') and m.component=?", name),
            "details": f"kb_component('{name}')"}


def read(path: str, page=None) -> dict:
    """An authored page under knowledge/, by path, a section at a time."""
    raw = path.strip().lstrip("/").removeprefix("knowledge/")
    target = (R.KNOWLEDGE / raw).resolve()
    if R.KNOWLEDGE.resolve() not in target.parents:
        return {"ok": False, "error": "path is outside knowledge/"}
    for cand in (target, target.with_suffix(".md")):
        if cand.is_file():
            parts = re.split(r"(?m)^(?=#{1,3} )", cand.read_text())
            items = [{"section": (p.splitlines() or [""])[0].lstrip("# "), "text": p} for p in parts if p.strip()]
            gen = _generated(cand.stem)
            if gen:                                     # a component's page opens with what the code says today
                items.insert(0, gen)
            return _paged({"path": cand.relative_to(R.KNOWLEDGE).as_posix()}, items, page)
    folder = target if target.is_dir() else target.parent
    return {"ok": False, "error": f"no document at knowledge/{raw}",
            "contents": sorted(x.name for x in folder.iterdir()) if folder.is_dir() else []}


# --------------------------------------------------------------------------- flow, search
def _uses(identifier: str) -> list[dict]:
    """Every place a task name, constant, enum member, config key or literal is used, in any
    repo: the cross-repo join for things that travel as a string, not as a call."""
    s, key = store(), identifier.strip()
    rows = s.q("select e.*, n.component comp, n.name mname from edge e join node n on n.id=e.src "
               "where e.kind in ('USES','READS_CONFIG') and (json_extract(e.props,'$.value')=?1 or e.dst like ?2 "
               "or e.dst like ?3 or e.dst like ?4) order by e.repo, e.path, e.line",
               key, f"%:{key}", f"%.{key}", f'%:"{key}"')
    out = []
    for e in rows:
        m = s.node(e["src"])
        eff = sorted({x["effect"] for x in _effects(m)}) if m else []
        rpcs = [x["dst"].split(":", 2)[2] for x in s.out(e["src"], "CALLS_RPC")][:6]
        out.append({"component": e["comp"], "repo": e["repo"], "at": _at(e), "method": e["mname"],
                    "as": e["dst"].split(":", 2)[2], **({"effects": eff} if eff else {}),
                    **({"calls_rpc": rpcs} if rpcs else {})})
    for d in s.q("select * from node where kind='DeployUnit' and (props like ?1)", f'%"{key}"%'):
        out.append({"component": d["component"], "repo": d["repo"], "at": _at(d), "in_file": d["name"],
                    "as": "key or name in a config/deploy file"})
    return out


@functools.lru_cache(maxsize=1)
def _flow_files() -> tuple[list, dict]:
    import yaml
    d = R.ROOT / "knowledge" / "flows"
    load = lambda f: (yaml.safe_load((d / f).read_text()) or {}) if (d / f).is_file() else {}
    return load("task-flows.yaml").get("flows", []), {r["task_name"]: r for r in load("task-names.yaml").get("rows", [])}


def _authored(key: str) -> tuple[dict | None, list[dict], list[str]]:
    """The authored hop order for a flow, task name or fbName, each hop checked against the code:
    the method at its evidence line is named, and `verified` says whether that method still
    shows the hop's token. Returns (head, steps, stale hops)."""
    flows, rows = _flow_files()
    task = key if key in rows else next((t for t, r in rows.items() if key in (r.get("fb_name"), r.get("task_type"))), None)
    route = rows.get(task or "", {})
    for f in flows:
        names = (f.get("applies_to") or {}).get("task_names") or []
        if not (f["name"] == key or key in names or (task and task in names)):
            continue
        steps, stale = [], []
        for st in f["steps"]:
            st = {k: st.get(k) for k in ("from", "to", "via", "carries", "condition", "evidence", "shows") if st.get(k)}
            for end in ("from", "to"):
                if st.get(end) == "HANDLER":
                    st[end] = route.get("handled_by") or "HANDLER"
            if st.get("carries") == "TASK_NAME":
                st["carries"] = task or "TASK_NAME"
            m = re.match(r"([\w\-]+) ([\w./\-]+):(\d+)", st.get("evidence") or "")
            if m:
                repo, path, line = R.repo_of(m.group(1)) or m.group(1), m.group(2), int(m.group(3))
                r = store().q("select * from node where kind='Method' and repo=? and path=? and line<=? and "
                              "coalesce(end_line,line)>=? order by line desc limit 1", repo, path, line, line)
                f_ = R.checkout(repo) / path if r else None
                if r and f_.is_file():
                    body = "\n".join(f_.read_text(errors="replace").split("\n")[r[0]["line"] - 1:r[0]["end_line"] or r[0]["line"]])
                    st["symbol"] = r[0]["name"].rsplit(".", 1)[-1]
                    st["verified"] = str(st.get("shows", "")) in body or bool(store().q(      # or a constant whose value it is
                        "select 1 from edge where src=? and kind='USES' and json_extract(props,'$.value')=?", r[0]["id"], st.get("shows")))
                else:
                    st["verified"] = False
                if not st["verified"]:
                    stale.append(f"{st.get('from')} -> {st.get('to')} ({st.get('evidence')})")
            steps.append(st)
        return ({"flow": f["name"], "task": task, "summary": " ".join((f.get("summary") or "").split()),
                 "routing": route or None}, steps, stale)
    return ({"flow": None, "task": task, "routing": route} if task else None), [], []


def _entered_from(mids: list[str], depth: int = 6) -> list[dict]:
    """The entry points (GraphQL field, RPC, listener, scheduler, main) whose call path reaches
    one of these methods: what triggers a send. Walks callers in the same repo only."""
    s, seen, out, todo = store(), set(), {}, [(m, m, 0) for m in mids]
    while todo:
        mid, sender, d = todo.pop()
        if mid in seen or d > depth:
            continue
        seen.add(mid)
        ents = sorted(e["src"].split(":", 2)[2] for e in s.into(mid, "ENTERS"))
        if ents and mid not in out:             # entry points sharing one dispatcher method: one item
            out[mid] = {"entry": ents[0] if len(ents) == 1 else ents, "method": mid.split(":", 2)[2].rsplit(".", 1)[-1],
                        "reaches": sender.split(":", 2)[2].rsplit(".", 1)[-1], "hops": d}
        todo += [(e["src"], sender, d + 1) for e in s.into(mid, "CALLS")]
    return sorted(out.values(), key=lambda x: (x["hops"], x["method"]))


def flow(name: str | None = None, page=None) -> dict:
    """A task, by its name, type or command: every site in every repo that names it (who
    builds it, who dispatches on it, who completes it), plus the authored hop order if one
    exists. Sites that send (kafka-send, task-sdk) are the producers; the rest dispatch."""
    if not name:
        return {"ok": False, "error": "pass a task name, task type or command, e.g. FbWorkerPodScaleAppWorker"}
    items = []
    for e in store().q("select e.*, n.component comp from edge e join node n on n.id=e.src where e.kind in "
                       "('SENDS_TASK','HANDLES_TASK') and e.dst=? order by e.kind desc, e.repo, e.path, e.line",
                       nid("TaskType", "", name.strip())):
        items.append({"relation": "sends" if e["kind"] == "SENDS_TASK" else "handles", "as": e["props"]["field"],
                      "component": e["comp"], "at": _at(e), "method": e["src"].split(":", 2)[2].rsplit(".", 1)[-1],
                      **({"expr": e["props"]["expr"]} if e["props"].get("expr") else {})})
    items += [{"relation": "entered_from", **x} for x in _entered_from([e["src"] for e in store().q(
        "select src from edge where kind='SENDS_TASK' and dst=?", nid("TaskType", "", name.strip()))])]
    items += [{"relation": "site", **u} for u in _uses(name)]
    authored, steps, stale = _authored(name.strip())
    items = [{"relation": "authored_step", **st} for st in steps] + items
    names = [name] + [v for k, v in ((authored or {}).get("routing") or {}).items()
                      if k in ("task_name", "task_type", "fb_name") and v]
    for extra in names[1:]:                             # the flow's task name, type and fbName are sites too
        items += [{"relation": "site", **u} for u in _uses(extra)]
    seen, cards = set(), []
    for it in items:                                    # the method at each hop and site, with what it does
        ev = it.get("evidence") or it.get("at") or ""
        m = re.search(r"([\w\-]+)[ :]([\w./\-]+\.(?:java|py)):(\d+)", ev)
        if not m:
            continue
        r = store().q("select id from node where kind='Method' and repo=? and path=? and line<=? and "
                      "coalesce(end_line,line)>=? order by line desc limit 1",
                      R.repo_of(m.group(1)) or m.group(1), m.group(2), int(m.group(3)), int(m.group(3)))
        if r and r[0]["id"] not in seen:
            seen.add(r[0]["id"])
            cards.append({"relation": "method", **_card(store().node(r[0]["id"]))})
    items += cards[:24]
    if not items:
        return {"ok": False, "error": f"no site in any repo names {name!r}",
                "hint": "task names are exact strings from the code; `search` finds them from plain words"}
    gaps = [{"gap": "stale_authored_step", "detail": f"{x}: the method at this line no longer shows the hop; "
             "read the code, the hop order may have changed"} for x in stale]
    gaps += [{"gap": "dynamic_values", "detail": "a task name that only arrives at run time (from a DMS "
             "response, a message field) has no site here; trace the handler to see where it is read."}]
    comps = sorted({i["component"] for i in items if i.get("component")})
    return _paged({"task": name, "components_naming_it": comps, "authored": authored}, items, page, gaps)


def search(query: str, kinds: list[str] | None = None, page=None) -> dict:
    """Plain words -> where to look: the likeliest components, then code, facts, files and
    pages that match. A hit is a pointer; confirm it with `component`, `trace` or the code."""
    from harness import search as S
    hits = S.rank(store(), query, kinds, limit=int(os.environ.get("E5_SEARCH_HITS", 60)))
    if not hits:
        return {"ok": False, "error": "nothing matched", "terms": S.terms(query)}
    items, bodies = [], 0
    for h in hits:
        if h["kind"] == "code" and h["ref"]:
            m = store().node(h["ref"])
            if m:
                items.append({"kind": "code", **_card(m, full=len(items) < 12)})
                continue
        it = {"kind": h["kind"], "component": h["component"], "title": h["title"], "at": h["at"] or None,
              "match": " ".join(h["snip"].split())[:220]}
        if h["kind"] in ("file", "page") and bodies < 4:   # the best non-code hits come with their text
            row = store().db.execute("select body from fts where rowid=?", (h["rowid"],)).fetchone()
            if row:
                it["text"] = row[0][:1800]; bodies += 1
        items.append(it)
    return _paged({"query": query, "likely_components": S.likely(store(), query, hits),
                   "note": "pointers, not evidence"}, items, page)


def _newest_release(rid: str) -> str | None:
    """Newest release/vX.Y.Z in the local bare mirror (no network: as fresh as the last fetch)."""
    import subprocess
    d = os.path.expanduser(f"~/.e5/cache/{rid}.git")
    r = subprocess.run(["git", "-C", d, "for-each-ref", "--format=%(refname:short)", "refs/heads/release/"],
                       capture_output=True, text=True)
    rel = [b for b in r.stdout.split() if _vkey(b)]
    return max(rel, key=_vkey) if rel else None


def _vkey(branch) -> tuple | None:
    m = re.fullmatch(r"release/v(\d+(?:\.\d+)*)", str(branch or ""))
    return tuple(map(int, m.group(1).split("."))) if m else None


def freshness(_arg=None, page=None) -> dict:
    """Per repo: the branch and commit the registry pins, the commit the graph was built from,
    the checkout's commit, the newest release branch in the mirror and what QA runs. Any
    disagreement is a gap. Also: extractor surfaces that failed, and pages whose prose was not
    re-read since their pinned commit moved."""
    built = collections.defaultdict(set)
    failed = []
    for r in store().q("select repo, surface, commit_ as sha, status, detail from run"):
        built[r["repo"]].add(r["sha"])
        if r["status"] != "ok":
            failed.append(f"{r['repo']} {r['surface']}: {r['status']} {(r['detail'] or '')[:160]}")
    items, gaps = [], []
    for rid, reg in R.registry().items():
        pin, head, b = str(reg.get("commit") or ""), R.commit(rid) or "", reg.get("branch")
        it = {"repo": rid, "branch": b, "pinned": pin, "checkout": head[:10] or None,
              "graph": sorted(c[:10] for c in built.get(rid, ()) if c) or None,
              "deployed_in_qa": reg.get("deployed_in_qa")}
        new = _newest_release(rid)
        if new and _vkey(b) and _vkey(new) > _vkey(b):
            it["newer_release"] = new
            gaps.append(f"{rid}: indexed {b}, mirror has {new} (run /e5-sync)")
        if not head:
            gaps.append(f"{rid}: no checkout")
        elif pin and not head.startswith(pin):
            gaps.append(f"{rid}: registry pins {pin}, checkout is {head[:10]}")
        if head and built.get(rid) and built[rid] != {head}:
            gaps.append(f"{rid}: graph built from {sorted(c[:10] for c in built[rid])}, checkout is {head[:10]} (run e5 sync)")
        items.append(it)
    reread = []
    for p in sorted(R.KNOWLEDGE.rglob("*.md")):
        fm = dict(re.findall(r"^(commit|prose_reviewed_at_commit):\s*(\S+)", p.read_text(errors="replace").split("\n---", 1)[0], re.M))
        if fm.get("prose_reviewed_at_commit") and fm.get("commit") and fm["prose_reviewed_at_commit"] != fm["commit"]:
            reread.append(str(p.relative_to(R.ROOT)))
    gaps += [f"surface failed: {f}" for f in failed]
    gaps += [f"page not re-read since its commit moved: {p}" for p in reread]
    return _paged({"repos": len(items), "pages_to_reread": len(reread), "failed_surfaces": len(failed)},
                  items, page, gaps)


TOOLS = {"read": read, "component": component, "trace": trace, "impact": impact, "contract": contract,
         "flow": flow, "search": search, "freshness": freshness}

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("tool", choices=sorted(TOOLS)); ap.add_argument("arg")
    ap.add_argument("--repo"); ap.add_argument("--depth", type=int); ap.add_argument("--page")
    a = ap.parse_args()
    kw = {k: v for k, v in (("repo", a.repo), ("depth", a.depth), ("page", a.page)) if v is not None}
    print(json.dumps(TOOLS[a.tool](a.arg, **kw), indent=1, default=str))
