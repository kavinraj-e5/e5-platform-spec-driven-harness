"""The one place that knows where things are: the registry, the catalog and the checkouts.

Everything else (extractors, query, gates, hooks) asks here. Nothing else parses
registry.yaml or walks platform/.
"""
from __future__ import annotations
import fnmatch, functools, os, subprocess
from pathlib import Path
import yaml

ROOT = Path(os.environ.get("E5_KB_ROOT") or Path(__file__).resolve().parent.parent)
PLATFORM = ROOT / "platform"
GRAPH = ROOT / "graph"
KNOWLEDGE = ROOT / "knowledge"
DB = GRAPH / "platform.db"
WORKTREES = Path(os.environ.get("E5_WORKTREES") or Path.home() / ".e5" / "worktrees")


@functools.lru_cache(maxsize=None)
def registry() -> dict[str, dict]:
    """repo id -> its registry entry."""
    data = yaml.safe_load((ROOT / "registry.yaml").read_text())
    return {r["id"]: r for r in data.get("repos", [])}


@functools.lru_cache(maxsize=None)
def components() -> dict[str, dict]:
    """component name -> its catalog entry, in catalog order."""
    out = {}
    for f in sorted((ROOT / "catalog").glob("[0-9]*.yaml")):
        for c in (yaml.safe_load(f.read_text()) or {}).get("components", []) or []:
            out[c["name"]] = c
    return out


@functools.lru_cache(maxsize=None)
def checkout(repo: str) -> Path | None:
    """The folder under platform/ holding this repo at its indexed release, or None."""
    if not PLATFORM.is_dir():
        return None
    for depth in ("*", "*/*"):
        for p in PLATFORM.glob(f"{depth}/{repo}"):
            if p.is_dir() and ((p / ".git").exists() or any(p.iterdir())):
                return p
    return None


@functools.lru_cache(maxsize=None)
def commit(repo: str) -> str | None:
    """The full commit of the checkout: the key every fact of this repo is recorded against."""
    d = checkout(repo)
    if not d:
        return None
    r = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or None


def dirty(repo: str) -> bool:
    d = checkout(repo)
    if not d:
        return False
    r = subprocess.run(["git", "-C", str(d), "status", "--porcelain"], capture_output=True, text=True)
    return bool(r.stdout.strip())


@functools.lru_cache(maxsize=None)
def _by_repo() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for c in components().values():
        r = (c.get("source") or {}).get("repo")
        if r and r != "UNKNOWN":
            out.setdefault(r, []).append(c)
    return out


def components_of(repo: str) -> list[str]:
    return [c["name"] for c in _by_repo().get(repo, [])]


def component_of(repo: str, path: str | None) -> str | None:
    """Which catalog component a file belongs to. A repo can hold several (platform-core holds
    every workflow role): the component whose declared source paths match most specifically
    wins; with no match, the component named after the repo, else the repo's first."""
    cands = _by_repo().get(repo, [])
    if not cands:
        return None
    best, best_len = None, -1
    if path:
        for c in cands:
            for pat in (c.get("source") or {}).get("paths") or []:
                if "**" not in pat and "*" not in pat and path != pat:
                    continue
                if fnmatch.fnmatch(path, pat.replace("**", "*")) and len(pat) > best_len:
                    best, best_len = c["name"], len(pat)
    if best:
        return best
    names = [c["name"] for c in cands]
    return repo if repo in names else names[0]


def repo_of(component: str) -> str | None:
    c = components().get(component)
    r = ((c or {}).get("source") or {}).get("repo")
    return r if r and r != "UNKNOWN" else None


def is_test(path: str) -> bool:
    p = "/" + path.lower()
    return any(s in p for s in ("/src/test/", "/tests/", "/test/", "/testfixtures/")) or \
        p.rsplit("/", 1)[-1].startswith("test_") or p.endswith(("test.java", "tests.java", "_test.py"))


def rel(repo: str, p: Path | str) -> str:
    """A path as facts record it: relative to the repo's checkout."""
    d = checkout(repo)
    return str(Path(p).resolve().relative_to(d.resolve())) if d else str(p)
