#!/usr/bin/env python3
"""The QA stage's bookkeeping: run a repo's own test suite and say whether a change set may ship.

    e5 qa run <changeset> <repo> --baseline   the suite on the commit the change started from
    e5 qa run <changeset> <repo>              the suite on the change-set worktree
    e5 qa status <changeset>                  what ran, and what it found
    e5 qa check <changeset>                   exit 0 only if the change set may ship
    e5 qa suite                               put the QA team's container suite under qa/suite, with the harness's additions
    e5 qa gradle <changeset|-> <gradle args>  run a suite task with Java 21, credentials and change-set worktrees wired in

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


SUITE_URL = "https://github.com/element5inc/e5-platform-support-suite.git"
SUITE_BRANCH = "subsystem-automation"
SUITE = Path(os.environ.get("E5_QA_SUITE", W.KB / "qa" / "suite"))
ADDITIONS = W.KB / "qa" / "additions"
LOCAL = "e5-harness"                 # local branch: upstream tip + the harness's additions
# harness repo id -> the suite's service name, where they differ
_SUITE_NAME = {"interface": "platform-interface"}
_PORTS = (5433, 9092, 8091)
_ID = ["-c", "user.name=e5-harness", "-c", "user.email=e5-harness@localhost"]


def _git(*a, env=None):
    return subprocess.run(["git", "-C", str(SUITE), *a], env=env, capture_output=True, text=True)


def _apply_additions() -> list[str]:
    """Copy what the harness has written for the suite and upstream has not merged yet
    (qa/additions/<name>/): test sources, a service entry, the report class map."""
    done = []
    for add in sorted(p for p in ADDITIONS.iterdir() if p.is_dir()) if ADDITIONS.is_dir() else []:
        if (add / "src").is_dir():
            shutil.copytree(add / "src", SUITE / "src", dirs_exist_ok=True)
        frag, topo = add / "services.yaml", SUITE / "src/test/resources/subsystem-services.yaml"
        if frag.is_file() and f"\n  {add.name}:\n" not in topo.read_text():
            topo.write_text(topo.read_text().rstrip("\n") + "\n\n" + frag.read_text())
        cm, target = add / "class-map.json", SUITE / "src/test/resources/qa-report-class-to-component.json"
        if cm.is_file() and target.is_file():
            target.write_text(json.dumps({**json.loads(target.read_text()), **json.loads(cm.read_text())}, indent=2) + "\n")
        done.append(add.name)
    return done


def suite() -> int:
    """Put the QA team's container suite under qa/suite and make it ready to run.

    The local branch `e5-harness` is the upstream tip plus the harness's own additions as one
    local commit. It is rebuilt on every sync. A clone that is on another branch, or has
    uncommitted work (scenarios being written for a change set), is only fetched: nothing
    of the user's is ever overwritten. The token travels in the environment."""
    import credentials
    env = {**os.environ, **credentials.git_env()}
    if not (SUITE / ".git").exists():
        SUITE.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "--branch", SUITE_BRANCH, SUITE_URL, str(SUITE)],
                           env=env, capture_output=True, text=True)
    else:
        r = _git("fetch", "--prune", SUITE_URL, f"+refs/heads/{SUITE_BRANCH}:refs/remotes/origin/{SUITE_BRANCH}", env=env)
    if r.returncode:
        print(f"QA suite NOT available: {r.stderr.strip()[-300:]}"); return 1
    branch = _git("branch", "--show-current").stdout.strip()
    dirty = bool(_git("status", "--porcelain").stdout.strip())
    if dirty or branch not in (LOCAL, SUITE_BRANCH):
        print(f"QA suite fetched, not updated: qa/suite is on '{branch}'" + (" with uncommitted work" if dirty else "")
              + f". To rebuild: commit that work, then `git -C qa/suite checkout {LOCAL}` and run this again.")
    else:
        _git("checkout", "-q", "-B", LOCAL, f"origin/{SUITE_BRANCH}")
        added = _apply_additions()
        if _git("status", "--porcelain").stdout.strip():
            _git("add", "-A"); _git(*_ID, "commit", "-q", "-m", "harness additions, not yet upstream: " + ", ".join(added))
        tip = _git("log", "-1", "--format=%h %ad", "--date=short", f"origin/{SUITE_BRANCH}").stdout.strip()
        print(f"QA suite ready: qa/suite on '{LOCAL}' = upstream {SUITE_BRANCH} ({tip})"
              + (f" + harness additions: {', '.join(added)}" if added else ""))
    # The suite's build fails when config/local.properties is absent (its loader returns a map
    # with no getProperty). An empty file is enough; every value comes from the environment.
    lp = SUITE / "config" / "local.properties"
    if not lp.exists():
        lp.write_text("# created by the e5 harness; values are passed in the environment by `e5 qa gradle`\n")
    import socket
    busy = [p_ for p_ in _PORTS if socket.socket().connect_ex(("127.0.0.1", p_)) == 0]
    jdk21 = CC._host_jdks().get(21)
    runtime = shutil.which("docker") or shutil.which("podman")
    print(f"  java 21: {jdk21 or 'MISSING'} | container runtime: {runtime or 'MISSING'} | "
          + (f"host ports in use (the suite needs them free): {busy}" if busy else "ports 5433 9092 8091 free"))
    return 0


def _test_key() -> tuple[Path, str]:
    """A throwaway RSA key pair for workflow-api scenarios, kept outside every repo. The
    service verifies test tokens with the public half; no identity provider is involved."""
    key = Path.home() / ".e5" / "qa" / "workflow-api-test-key.pem"
    if not key.is_file():
        key.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                        "-out", str(key)], check=True, capture_output=True)
        key.chmod(0o600)
    der = subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"],
                         check=True, capture_output=True).stdout
    import base64
    return key, base64.b64encode(der).decode()


def gradle(changeset: str, args: list[str]) -> int:
    """Run a suite Gradle task with everything it needs passed in the environment: Java 21,
    the container runtime, JFrog credentials for image builds, the workflow-api test key, and
    for a change set, each of its worktrees as the source of that service. Nothing is written
    into the suite's config, so no credential lands in a file."""
    if not (SUITE / "gradlew").is_file():
        print("no QA suite at qa/suite; run: ./e5 qa suite"); return 1
    env = dict(os.environ)
    jdk21 = CC._host_jdks().get(21)
    if jdk21:
        env["JAVA_HOME"] = str(jdk21)
    if "SUBSYSTEM_CONTAINER_RUNTIME" not in env and shutil.which("docker"):
        env["SUBSYSTEM_CONTAINER_RUNTIME"] = "docker"
    jf = CC._jfrog_env()
    if jf:
        env.setdefault("ARTIFACTORY_CREDS_USR", jf["JFROG_USER"]); env.setdefault("ARTIFACTORY_CREDS_PSW", jf["JFROG_TOKEN"])
    key, pub = _test_key()
    env.setdefault("WORKFLOW_API_JWT_PRIVATE_KEY_FILE", str(key)); env.setdefault("WORKFLOW_API_JWT_PUBLIC_KEY_PEM", pub)
    if changeset != "-":
        trees = W.TREES / changeset
        for wt in sorted(trees.iterdir()) if trees.is_dir() else []:
            name = _SUITE_NAME.get(wt.name, wt.name).upper().replace("-", "_")
            env[f"SUBSYSTEM_REPO_OVERRIDE_{name}"] = str(wt)
            print(f"  {wt.name}: built from the change-set worktree {wt}")
    return subprocess.call([str(SUITE / "gradlew"), "--no-daemon", *args], cwd=SUITE, env=env)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("changeset"); p.add_argument("repo"); p.add_argument("--baseline", action="store_true")
    for c in ("status", "check"):
        sub.add_parser(c).add_argument("changeset")
    sub.add_parser("suite")
    p = sub.add_parser("gradle"); p.add_argument("changeset", help="a change set id, or - for none")
    p.add_argument("args", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.cmd == "suite":
        return suite()
    if a.cmd == "gradle":
        return gradle(a.changeset, a.args)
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
