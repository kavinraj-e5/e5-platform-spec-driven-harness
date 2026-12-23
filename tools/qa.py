#!/usr/bin/env python3
"""The QA stage's bookkeeping: run a repo's own test suite and say whether a change set may ship.

    e5 qa run <changeset> <repo> --baseline   the suite on the commit the change started from
    e5 qa run <changeset> <repo>              the suite on the change-set worktree
    e5 qa status <changeset>                  what ran, and what it found
    e5 qa check <changeset>                   exit 0 only if the change set may ship

The agent does not guess a build command: the toolchain resolver is tools/check_compiles.py's
(JDK by the repo's declared level, host Maven or a container, the Gradle wrapper), so a repo that
compiles in `e5 sync` runs its tests here the same way.

A run records the failing test names. A change run is judged against the baseline: a test that
already failed on the release is an old failure, not the feature's. Without a baseline every
failure counts as new, which is the safe reading.

Results go to .e5/changesets/<id>/qa/<repo>.<baseline|change>.json. `check` also needs
`status: passed` in qa.md, which the e5-qa skill writes only after the user accepts the result.
"""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_compiles as CC
import workspace as W

# ponytail: unit suites only. The container and environment suites are driven by the e5-qa
# skill through e5-platform-support-suite; record their outcome in qa.md, not here.
_REPORT_GLOBS = ("**/surefire-reports/TEST-*.xml", "**/build/test-results/**/TEST-*.xml", "e5-qa-junit.xml")


def summarise(tree: Path) -> dict:
    """Totals and failing test names from every JUnit XML report under `tree`."""
    total = failed = skipped = 0
    failing = []
    for pat in _REPORT_GLOBS:
        for f in tree.glob(pat):
            try:
                root = ET.parse(f).getroot()
            except ET.ParseError:
                continue
            for case in root.iter("testcase"):
                total += 1
                if case.find("skipped") is not None:
                    skipped += 1
                elif case.find("failure") is not None or case.find("error") is not None:
                    failed += 1
                    failing.append(f"{case.get('classname', '')}#{case.get('name', '')}")
    return {"tests": total, "failed": failed, "skipped": skipped, "failing": sorted(set(failing))}


def _argv(tree: Path, meta: dict, work: Path) -> tuple[list[str], dict, str]:
    lang, build = meta.get("language"), meta.get("build")
    if lang == "python":
        return ([sys.executable, "-m", "pytest", "-q", "--junitxml", str(tree / "e5-qa-junit.xml")], {}, "pytest")
    if (lang, build) not in CC.APPLICABLE:
        return [], {}, f"no test runner for language={lang} build={build}"
    m2 = Path(os.environ.get("E5_M2", Path.home() / ".e5" / "m2")); m2.mkdir(parents=True, exist_ok=True)
    settings = work / "settings.xml"; settings.write_text(CC._MVN_SETTINGS)
    java = CC._required_java(tree, build)
    # Gradle: --continue so one failing module does not hide the others' results.
    return CC._cmd(tree, build, java, CC._host_jdks(), m2, settings, goals=("test", "test --continue"))


def run(changeset: str, repo: str, baseline: bool) -> dict:
    _, reg = W.registry()
    if repo not in reg:
        raise SystemExit(f"unknown repo id {repo!r}; see registry.yaml")
    meta = reg[repo]
    work = Path(tempfile.mkdtemp(prefix=f"e5-qa-{repo}-"))
    try:
        ref = None
        if baseline:
            # The commit the change started from, not the branch tip: the mirror moves on every
            # fetch, and a baseline taken on newer code would blame or excuse the wrong tests.
            wt = W.TREES / changeset / repo
            if wt.is_dir():
                mb = subprocess.run(["git", "-C", str(wt), "merge-base", "HEAD", meta.get("branch", "")],
                                    capture_output=True, text=True)
                ref = mb.stdout.strip() or None
            ref = ref or meta.get("commit") or meta.get("branch", "")
            tree = work / "src"
            err = CC._export(repo, ref, tree)
            if err:
                raise SystemExit(err)
        else:
            tree = W.TREES / changeset / repo
            if not tree.is_dir():
                raise SystemExit(f"no worktree at {tree}; run: e5 workspace add {changeset} {repo}")
            for stale in [p for pat in _REPORT_GLOBS for p in tree.glob(pat)]:
                stale.unlink()          # a report left by an earlier run must not be counted again
        argv, extra, how = _argv(tree, meta, work)
        if not argv:
            res = {"ran": False, "how": how}
        else:
            t = time.time()
            r = subprocess.run(argv, cwd=tree, env={**os.environ, **extra, **CC._jfrog_env()},
                               capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               timeout=int(os.environ.get("E5_QA_TIMEOUT", "3600")))
            res = {"ran": True, "how": how, "exit": r.returncode, "seconds": round(time.time() - t),
                   **summarise(tree)}
            if res["tests"] == 0:       # a build that broke before any test ran is not "0 failures"
                res["ran"] = False
                res["how"] = f"{how}: no test report produced; " + ((r.stdout or "") + (r.stderr or "")).strip()[-400:]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    res.update(repo=repo, kind="baseline" if baseline else "change", branch=meta.get("branch"), ref=ref,
               at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    d = W.cs_dir(changeset) / "qa"; d.mkdir(exist_ok=True)
    (d / f"{repo}.{res['kind']}.json").write_text(json.dumps(res, indent=1) + "\n")
    return res


def status(changeset: str) -> dict:
    cs = W.STATE / "changesets" / changeset
    if not cs.is_dir():
        raise SystemExit(f"no change set {changeset!r}")
    repos = {}
    for f in sorted((cs / "qa").glob("*.json")) if (cs / "qa").is_dir() else []:
        r = json.loads(f.read_text())
        repos.setdefault(r["repo"], {})[r["kind"]] = r
    problems = []
    for repo, kinds in repos.items():
        ch, base = kinds.get("change"), kinds.get("baseline")
        if not ch:
            problems.append(f"{repo}: the suite has not run on the change"); continue
        if not ch.get("ran"):
            problems.append(f"{repo}: the suite did not run on the change ({ch.get('how')})"); continue
        old = set(base["failing"]) if base and base.get("ran") else set()
        new = [t for t in ch["failing"] if t not in old]
        ch["new_failures"] = new
        if new:
            problems.append(f"{repo}: {len(new)} new failing test(s), first: {new[0]}")
        if base and base.get("ran") and ch["tests"] < base["tests"]:
            problems.append(f"{repo}: fewer tests ran on the change ({ch['tests']}) than on the release ({base['tests']})")
    qa_md = cs / "qa.md"
    accepted = bool(qa_md.is_file() and re.search(r"^status:\s*passed\s*$", qa_md.read_text(), re.M | re.I))
    if not repos:
        problems.append("no test run is recorded")
    if not accepted:
        problems.append("qa.md does not say `status: passed` (the user has not accepted the QA result)")
    return {"changeset": changeset, "repos": repos, "accepted": accepted, "problems": problems}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("changeset"); p.add_argument("repo"); p.add_argument("--baseline", action="store_true")
    for c in ("status", "check"):
        sub.add_parser(c).add_argument("changeset")
    a = ap.parse_args()
    if a.cmd == "run":
        r = run(a.changeset, a.repo, a.baseline)
        if not r["ran"]:
            print(f"{r['repo']} ({r['kind']}): NOT RUN - {r['how']}"); return 1
        print(f"{r['repo']} ({r['kind']}): {r['tests']} tests, {r['failed']} failed, {r['skipped']} skipped, "
              f"{r['seconds']}s via {r['how']}")
        for t in r["failing"][:20]:
            print(f"  FAILED {t}")
        return 0                     # a failing test is a finding to classify, not a tool error
    s = status(a.changeset)
    for repo, kinds in s["repos"].items():
        for kind in ("baseline", "change"):
            r = kinds.get(kind)
            if r:
                print(f"  {repo:28} {kind:8} " + (f"{r['tests']} tests, {r['failed']} failed" if r.get("ran") else f"NOT RUN - {r['how'][:80]}"))
    for p_ in s["problems"]:
        print(f"  BLOCKS SHIPPING: {p_}")
    if not s["problems"]:
        print("  QA passed and accepted: the change set may ship")
    return 1 if (a.cmd == "check" and s["problems"]) else 0


if __name__ == "__main__":
    sys.exit(main())
