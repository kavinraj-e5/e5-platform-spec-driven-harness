"""Search: find where to START from plain words. Results are pointers, never evidence.

Lexical tier: SQLite FTS5 (BM25) over one corpus built from the graph:
  code      each method, with its source text
  fact      entry points, config keys, RPCs, tables, components (with their catalog role)
  file      non-code files (charts, configs, scripts, templates), in chunks
  page      authored knowledge pages, by section
Identifiers are also indexed split into words (`ScaleAppWorkerService` -> scale app worker
service), so a request in plain words can meet a name in the code.

The semantic tier (embeddings) plugs in behind `rank()`; see `semantic.py` when present.
"""
from __future__ import annotations
import collections, json, os, re
from . import repo as R
from .store import Store

STOP = set("a an and are as at be been being but by can could did do does for from had has have how i if in into is "
           "it its me my not of on or our so than that the their them then there these they this to was we were what "
           "when where which while who why will with would you your not no after before during when gets get got "
           "getting some any all each every one does doesn work working".split())
BODY_CAP = 3000


def split_ident(text: str) -> str:
    words = re.findall(r"[A-Za-z][a-z0-9]+|[A-Z]+(?![a-z])|\d+", text)
    return " ".join(w.lower() for w in words)


def _rows(store: Store):
    cache: dict = {}

    def source(repo: str, path: str, a: int, b: int) -> str:
        key = (repo, path)
        if key not in cache:
            f = (R.checkout(repo) or R.ROOT) / path
            cache[key] = f.read_text(errors="replace").splitlines() if f.is_file() else []
        return "\n".join(cache[key][max(0, a - 1):b])[:BODY_CAP]

    for m in store.nodes(kind="Method"):
        if m["props"].get("simple") in ("<init>", "<clinit>"):
            continue
        owner = re.split(r"[.:]", m["props"].get("owner", ""))[-1]
        body = source(m["repo"], m["path"], m["line"], m["end_line"] or m["line"])
        yield ("code", m["component"], m["repo"], f"{m['repo']}:{m['path']}:{m['line']}", m["id"],
               f"{owner}#{m['props'].get('simple')}", body)
    for kind in ("EntryPoint", "ConfigKey", "Constant"):
        for n in store.nodes(kind=kind):
            if kind == "Constant" and n["surface"] != "declared":
                continue
            yield ("fact", n["component"], n["repo"], f"{n['repo']}:{n['path']}:{n['line']}", n["id"],
                   f"{kind} {n['name']}", json.dumps(n["props"])[:600])
    for n in store.nodes(kind="Component"):
        yield ("fact", n["name"], n["props"].get("repo") or "", "", n["id"], f"Component {n['name']}",
               f"{n['props'].get('role', '')} {n['props'].get('kind', '')} {n['props'].get('system', '')}")
    for kind in ("Rpc", "Table"):
        for n in store.nodes(kind=kind):
            owners = store.into(n["id"], "SERVES") or store.into(n["id"], "DECLARES")
            comp = (store.node(owners[0]["src"]) or {}).get("component") if owners else None
            yield ("fact", comp or (owners[0]["src"].split(":", 2)[2] if owners else None),
                   owners[0]["repo"] if owners else "", "", n["id"], f"{kind} {n['name']}", "")
    for c in store.q("select * from chunk"):
        yield ("file", c["component"], c["repo"], f"{c['repo']}:{c['path']}:{c['line']}", "",
               c["title"], c["body"])
    for p in sorted(R.KNOWLEDGE.rglob("*.md")):
        rel = p.relative_to(R.KNOWLEDGE).as_posix()
        if rel.startswith("in-flight/"):
            continue
        comp = p.stem if p.stem in R.components() else next(
            (c for c in sorted(R.components(), key=len, reverse=True) if p.stem.startswith(c + "-")), None)
        for part in re.split(r"(?m)^(?=#{1,3} )", p.read_text()):
            if part.strip():
                head = (part.splitlines() or [""])[0].lstrip("# ")
                yield ("page", comp, "", f"knowledge/{rel}", "", f"{rel} :: {head}", part[:BODY_CAP])


def build(store: Store) -> int:
    db = store.db
    with db:
        db.execute("drop table if exists fts")
        db.execute("create virtual table fts using fts5(title, body, split, kind unindexed, component unindexed, "
                   "repo unindexed, at unindexed, ref unindexed, tokenize='unicode61')")
        n = 0
        for kind, comp, repo, at, ref, title, body in _rows(store):
            body = Store.redact(body)
            db.execute("insert into fts values(?,?,?,?,?,?,?,?)",
                       (title, body, split_ident(title + " " + body[:1500]), kind, comp, repo, at, ref))
            n += 1
    return n


def terms(query: str) -> list[str]:
    raw = re.findall(r"[A-Za-z_][\w\-.]*|\d{2,}", query)
    out = []
    for w in raw:
        for part in {w, *split_ident(w).split()}:
            p = part.strip("._-").lower()
            if len(p) > 1 and p not in STOP and p not in out:
                out.append(p)
    return out


def rank(store: Store, query: str, kinds: list[str] | None = None, limit: int = 60, variant: str | None = None) -> list[dict]:
    """`variant`: lexical | semantic | hybrid. Default: hybrid when the embedding index exists, else lexical."""
    from . import semantic
    variant = variant or os.environ.get("E5_SEARCH") or ("hybrid" if semantic.available(store) else "lexical")
    if variant == "lexical":
        return lexical(store, query, kinds, limit)
    return semantic.rank(store, query, kinds, limit, lexical(store, query, kinds, limit * 3) if variant == "hybrid" else None)


def lexical(store: Store, query: str, kinds: list[str] | None = None, limit: int = 60) -> list[dict]:
    ts = terms(query)
    if not ts:
        return []
    match = " OR ".join(f'"{t}"*' if len(t) > 3 else f'"{t}"' for t in ts)
    sql = ("select rowid, kind, component, repo, at, ref, title, snippet(fts, 1, '[', ']', ' … ', 18) snip, "
           "bm25(fts, 6.0, 1.0, 3.0) score from fts where fts match ?"
           + (f" and kind in ({','.join('?' * len(kinds))})" if kinds else "") + " order by score limit ?")
    return [dict(r) for r in store.db.execute(sql, (match, *(kinds or []), limit))]


def likely(store: Store, query: str, hits: list[dict], top: int = 6) -> list[dict]:
    """The components a request most likely concerns. With the embedding tier this vote is taken
    from the nearest rows by meaning: on 32 plain-word requests (evals/locate_dev.py, 2026-12-06)
    that put the right component first 18 times, against 10 for word match and 13 for the fusion."""
    from . import semantic
    if semantic.available(store) and os.environ.get("E5_SEARCH") != "lexical":
        hits = semantic.rank(store, query, None, 60, None)
    return components(hits, top)


def components(hits: list[dict], top: int = 6) -> list[dict]:
    """Which components the hits point at, by rank-weighted vote."""
    score = collections.Counter()
    for i, h in enumerate(hits):
        if h["component"]:
            score[h["component"]] += 1.0 / (i + 8)
    total = sum(score.values()) or 1
    return [{"component": c, "share": round(v / total, 2)} for c, v in score.most_common(top)]
