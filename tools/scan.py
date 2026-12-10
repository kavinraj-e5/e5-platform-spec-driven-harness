#!/usr/bin/env python3
"""Run the deterministic scanners that are installed over one checkout or worktree.

    python3 tools/scan.py <folder>

  gitleaks     committed secrets (values are redacted in the output)
  hadolint     Dockerfiles
  kube-linter  Helm charts and Kubernetes manifests
  semgrep      the known-issue rules in rules/

A scanner that is not on PATH is reported as "not run", never as clean. Findings are facts
about the files; an agent reports them with the scanner's name and does not re-derive them.
"""
from __future__ import annotations
import shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(folder: str) -> int:
    d = Path(folder).resolve()
    docker = [str(p) for p in d.rglob("Dockerfile*") if p.is_file() and ".git/" not in str(p)]
    runs = [("gitleaks", ["gitleaks", "dir", str(d), "--redact=100", "--no-banner"], True),
            ("hadolint", ["hadolint", "--no-fail", *docker], bool(docker)),
            ("kube-linter", ["kube-linter", "lint", str(d)], True),
            ("semgrep", ["semgrep", "scan", "--quiet", "--metrics=off", "--config", str(ROOT / "rules"), str(d)],
             (ROOT / "rules").is_dir())]
    bad = 0
    for name, cmd, applies in runs:
        if not applies:
            print(f"== {name}: nothing to scan"); continue
        if not shutil.which(cmd[0]):
            print(f"== {name}: NOT RUN (not installed)"); continue
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        out = (r.stdout + r.stderr).strip()
        print(f"== {name}: exit {r.returncode}\n{out[-6000:]}" if out else f"== {name}: clean")
        bad += r.returncode != 0
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
