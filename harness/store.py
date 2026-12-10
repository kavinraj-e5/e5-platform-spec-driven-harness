"""The graph store: one SQLite file, graph/platform.db. Built, never committed.

Facts are owned by (repo, surface): re-extracting one surface of one repo replaces exactly
its rows, in one transaction, and touches nothing else. A crash leaves the previous facts.
"""
from __future__ import annotations
import json, re, sqlite3
from pathlib import Path
from .model import Node, Edge

SCHEMA = """
create table if not exists node(
  id text not null, kind text not null, repo text not null, name text not null,
  component text, commit_ text, path text, line int, end_line int, props text not null,
  surface text not null);
create table if not exists edge(
  src text not null, dst text not null, kind text not null, repo text not null,
  commit_ text, path text, line int, props text not null, surface text not null);
create table if not exists run(
  repo text not null, surface text not null, commit_ text, status text not null,
  detail text, nodes int, edges int, primary key(repo, surface));
create table if not exists chunk(
  repo text not null, surface text not null, kind text not null, component text,
  path text not null, line int, end_line int, title text, body text not null);
create index if not exists chunk_owner on chunk(repo, surface);
create index if not exists node_id on node(id);
create index if not exists node_kind on node(kind, name);
create index if not exists node_owner on node(repo, surface);
create index if not exists node_file on node(repo, path, line);
create index if not exists edge_src on edge(src, kind);
create index if not exists edge_dst on edge(dst, kind);
create index if not exists edge_owner on edge(repo, surface);
"""


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---- write -------------------------------------------------------------------------
    # A platform repo can hold a committed secret (one does). The graph is served to a model,
    # so anything secret-shaped is cut before it is stored: every props JSON and every chunk.
    _SECRET = re.compile(r'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abp]-[\w-]{10,}'
                         r'|(?<=://)[^/\s"\'@]+:[^@/\s"\']+(?=@)')

    @classmethod
    def redact(cls, text: str) -> str:
        return cls._SECRET.sub("<REDACTED>", text) if text else text

    def replace(self, repo: str, surface: str, nodes: list[Node], edges: list[Edge],
                commit: str | None = None, chunks: list[dict] | None = None) -> None:
        with self.db:                                   # one transaction: all or nothing
            self.db.execute("delete from chunk where repo=? and surface=?", (repo, surface))
            self.db.executemany(
                "insert into chunk values(?,?,?,?,?,?,?,?,?)",
                [(repo, surface, c["kind"], c.get("component"), c["path"], c.get("line"), c.get("end_line"),
                  c.get("title"), self.redact(c["body"])) for c in chunks or []])
            self.db.execute("delete from node where repo=? and surface=?", (repo, surface))
            self.db.execute("delete from edge where repo=? and surface=?", (repo, surface))
            self.db.executemany(
                "insert into node values(?,?,?,?,?,?,?,?,?,?,?)",
                [(n.id, n.kind, n.repo, n.name, n.component, n.commit or commit, n.path, n.line,
                  n.end_line, self.redact(json.dumps(n.props, sort_keys=True)), surface) for n in nodes])
            self.db.executemany(
                "insert into edge values(?,?,?,?,?,?,?,?,?)",
                [(e.src, e.dst, e.kind, e.repo, e.commit or commit, e.path, e.line,
                  self.redact(json.dumps(e.props, sort_keys=True)), surface) for e in edges])
            self.db.execute("insert or replace into run values(?,?,?,?,?,?,?)",
                            (repo, surface, commit, "ok", None, len(nodes), len(edges)))

    def replace_surface(self, surface: str, nodes: list[Node], edges: list[Edge]) -> None:
        """For a stage that spans repos (the link stage): replace everything it wrote before."""
        with self.db:
            self.db.execute("delete from node where surface=?", (surface,))
            self.db.execute("delete from edge where surface=?", (surface,))
            self.db.executemany(
                "insert into node values(?,?,?,?,?,?,?,?,?,?,?)",
                [(n.id, n.kind, n.repo, n.name, n.component, n.commit, n.path, n.line, n.end_line,
                  self.redact(json.dumps(n.props, sort_keys=True)), surface) for n in nodes])
            self.db.executemany(
                "insert into edge values(?,?,?,?,?,?,?,?,?)",
                [(e.src, e.dst, e.kind, e.repo, e.commit, e.path, e.line,
                  self.redact(json.dumps(e.props, sort_keys=True)), surface) for e in edges])

    def failed(self, repo: str, surface: str, commit: str | None, detail: str) -> None:
        """Record a failure and KEEP the facts of the last good run."""
        with self.db:
            self.db.execute(
                "insert into run values(?,?,?,?,?,null,null) on conflict(repo, surface) "
                "do update set status='failed', detail=excluded.detail",
                (repo, surface, commit, "failed", detail[:2000]))

    def done(self, repo: str, surface: str, commit: str | None) -> bool:
        r = self.db.execute("select commit_, status from run where repo=? and surface=?",
                            (repo, surface)).fetchone()
        return bool(r and commit and r["commit_"] == commit and r["status"] == "ok")

    # ---- read --------------------------------------------------------------------------
    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        d = dict(r)
        if "props" in d:
            d["props"] = json.loads(d["props"])
        if "commit_" in d:
            d["commit"] = d.pop("commit_")
        return d

    def q(self, sql: str, *args) -> list[dict]:
        return [self._row(r) for r in self.db.execute(sql, args)]

    def node(self, node_id: str) -> dict | None:
        r = self.q("select * from node where id=? limit 1", node_id)
        return r[0] if r else None

    def nodes(self, kind: str | None = None, repo: str | None = None, name: str | None = None,
              component: str | None = None) -> list[dict]:
        cond, args = [], []
        for col, v in (("kind", kind), ("repo", repo), ("name", name), ("component", component)):
            if v is not None:
                cond.append(f"{col}=?"); args.append(v)
        return self.q("select * from node" + (" where " + " and ".join(cond) if cond else ""), *args)

    def out(self, src: str, kind: str | None = None) -> list[dict]:
        return self.q("select * from edge where src=?" + (" and kind=?" if kind else "") + " order by line",
                      *([src, kind] if kind else [src]))

    def into(self, dst: str, kind: str | None = None) -> list[dict]:
        return self.q("select * from edge where dst=?" + (" and kind=?" if kind else "") + " order by repo, line",
                      *([dst, kind] if kind else [dst]))

    def runs(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from run order by repo, surface")]
