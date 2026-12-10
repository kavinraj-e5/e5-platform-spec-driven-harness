"""Everything that is not program code but decides how a component is built, configured and
deployed: charts, values, env configs, pipeline scripts, templates, Dockerfiles, build files.

These files have no call structure to extract, so each becomes one DeployUnit node (what it
is, the keys and environment variables it names) plus text chunks for `search`.
"""
from __future__ import annotations
import fnmatch, re
from harness import repo as R
from harness.model import Node, Edge, nid
from harness.pipeline import surface

SUFFIX = {".yaml": "yaml", ".yml": "yaml", ".properties": "properties", ".j2": "template",
          ".tpl": "template", ".sh": "script", ".gradle": "build", ".groovy": "pipeline",
          ".toml": "build", ".cfg": "config", ".conf": "config", ".env": "env", ".xml": "build"}
NAMES = {"Dockerfile": "dockerfile", "Jenkinsfile": "pipeline", "Makefile": "build"}
SKIP_DIRS = {".git", ".idea", ".vscode", "node_modules", "build", "target", "dist", "__pycache__",
             ".gradle", ".venv", "venv", "bin", "obj"}
MAX_BYTES, CHUNK_LINES = 300_000, 60
KEY = re.compile(r"^\s*-?\s*([A-Za-z_][\w.\-]*)\s*[:=]")
ENVVAR = re.compile(r"\$\{?([A-Z][A-Z0-9_]{2,})\}?|\bname:\s*['\"]?([A-Za-z][\w.\-]{2,})['\"]?\s*$")


FACT = {   # the lines of a file that carry a build or deploy decision, per kind
    "dockerfile": re.compile(r"^\s*(FROM|ENTRYPOINT|CMD|EXPOSE|ENV|ARG|USER|HEALTHCHECK)\b.*", re.I),
    "pipeline": re.compile(r"\bstage\s*\(\s*['\"]([^'\"]+)['\"]|^\s*(?:sh|bash)\s+['\"]{1,3}\s*(\S+\.sh\b[^'\"]*)"),
    "build": re.compile(r".*(Main-Class|mainClass|shadowJar|zipTree|sourceCompatibility|JavaLanguageVersion).*"),
    "yaml": re.compile(r"^\s*-?\s*([\w.\-]+)\s*:\s*['\"]?(\$\{[^}]+\}[^#\n]*)"),
    "properties": re.compile(r"^\s*([\w.\-]+)\s*=\s*(\$\{[^}]+\}.*)"),
}


def _facts(kind: str, lines: list[str]) -> list[str]:
    pat, out = FACT.get(kind), []
    for i, ln in enumerate(lines, 1):
        m = pat.search(ln) if pat else None
        if not m:
            continue
        got = [m.group(0)] if kind in ("dockerfile", "build") else [g for g in m.groups() if g]
        text = " <- ".join(" ".join(g.split()) for g in got) if kind in ("yaml", "properties") else " ".join(" ".join(got).split())
        out.append(f"{i}: {text[:140]}")
        if len(out) >= 40:
            break
    return out


def _kind(name: str) -> str | None:
    for n, k in NAMES.items():
        if name == n or name.startswith(n + ".") or name.startswith(n + "-") or name.endswith("." + n):
            return k
    for suf, k in SUFFIX.items():
        if name.endswith(suf):
            return k
    return None


@surface("files")
def files(repo: str):
    root = R.checkout(repo)
    exclude = (R.registry()[repo].get("files_exclude") or [])
    nodes, chunks = [], []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or SKIP_DIRS & set(rel.split("/")[:-1]) or R.is_test(rel):
            continue
        kind = _kind(p.name)
        if not kind or (kind == "build" and p.suffix == ".xml" and p.name != "pom.xml"):
            continue
        if any(fnmatch.fnmatch(rel, pat) for pat in exclude) or p.stat().st_size > MAX_BYTES:
            continue
        text = p.read_text(errors="replace")
        lines = text.splitlines()
        keys, env = [], []
        for ln in lines:
            m = KEY.match(ln)
            if m and m.group(1) not in keys:
                keys.append(m.group(1))
            for a, b in ENVVAR.findall(ln):
                v = a or b
                if v and v not in env:
                    env.append(v)
        nodes.append(Node("DeployUnit", repo, rel, path=rel, line=1, end_line=len(lines),
                          props={"type": kind, "keys": keys[:80], "names": env[:80], "lines": len(lines),
                                 **({"facts": f} if (f := _facts(kind, lines)) else {})}))
        for i in range(0, len(lines), CHUNK_LINES):
            body = "\n".join(lines[i:i + CHUNK_LINES])
            if body.strip():
                chunks.append({"kind": kind, "path": rel, "line": i + 1,
                               "end_line": min(len(lines), i + CHUNK_LINES), "title": rel, "body": body})
    return nodes, [], chunks
