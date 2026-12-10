"""Which method reads or writes which table (Java: JPA / Hibernate entities, HQL and SQL strings).

An entity class is tied to its table by `@Table(name=..)` (or the class name of an `@Entity`).
A method touches a table when its body, inside a persistence call, names the entity class or
the table in a query string. Write or read is decided by the verb: save, update, persist,
merge, delete, remove, or a query that starts with UPDATE / DELETE / INSERT, is a write.
"""
from __future__ import annotations
import re
from harness import repo as R, pipeline
from harness.model import Edge, nid
from harness.pipeline import surface

_PERSIST = re.compile(r"\b(createQuery|createNativeQuery|createMutationQuery|session\.|entityManager\.|getSession\(|"
                      r"CriteriaBuilder|jdbcTemplate\.|Repository\b)", re.I)
_WRITE_CALL = re.compile(r"\.(save|saveOrUpdate|update|persist|merge|delete|remove|executeUpdate)\(")
_WRITE_SQL = re.compile(r'"\s*(UPDATE|DELETE|INSERT)\b', re.I)


def _entities(root) -> dict[str, str]:
    out = {}
    for p in root.rglob("*.java"):
        if R.is_test(p.relative_to(root).as_posix()):
            continue
        text = p.read_text(errors="replace")
        if "@Entity" not in text and "@Table" not in text:
            continue
        m = re.search(r"@Table\(\s*(?:name\s*=\s*)?\"([^\"]+)\"", text)
        c = re.search(r"\bclass\s+(\w+)", text)
        if c:
            out[c.group(1)] = m.group(1) if m else c.group(1)
    return out


@surface("data", after=["calls"])
def data(repo: str):
    root = R.checkout(repo)
    ents = _entities(root)
    if not ents:
        return [], []
    tables = {t.lower(): t for t in ents.values()}
    # ponytail: name matching, not type resolution. A method that only passes an entity through
    # is not counted (it must be inside a persistence call); add type flow if this over-reports.
    word = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, sorted(set(ents) | set(ents.values()), key=len, reverse=True))))
    edges, files = [], {}
    for m in pipeline.STORE.nodes(kind="Method", repo=repo):
        if not m["path"] or not m["path"].endswith(".java") or R.is_test(m["path"]) or not m["line"]:
            continue
        if m["path"] not in files:
            f = root / m["path"]
            files[m["path"]] = f.read_text(errors="replace").split("\n") if f.is_file() else []
        lines = files[m["path"]][m["line"] - 1:(m["end_line"] or m["line"])]
        body = "\n".join(lines)
        if not _PERSIST.search(body) or body.lstrip().startswith("@Table"):
            continue
        writes = bool(_WRITE_CALL.search(body) or _WRITE_SQL.search(body))
        seen = set()
        for i, ln in enumerate(lines):
            for hit in word.findall(ln):
                t = ents.get(hit) or tables.get(hit.lower())
                if not t or t in seen:
                    continue
                if hit not in ents and '"' not in ln:        # a bare table name counts only inside a query string
                    continue
                seen.add(t)
                edges.append(Edge("WRITES" if writes else "READS", m["id"], nid("Table", "", t), repo,
                                  path=m["path"], line=m["line"] + i, props={"via": hit}))
    return [], edges
