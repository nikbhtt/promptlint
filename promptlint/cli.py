"""promptlint: lint prompt templates for prompt-injection exposure."""
from __future__ import annotations

import argparse
import json
import sys

from .files import iter_files, lint_file
from .rules import SEVERITIES, Policy


def to_markdown(findings) -> str:
    if not findings:
        return "# promptlint\n\nNo findings.\n"
    counts = {s: sum(1 for f in findings if f.severity == s) for s in reversed(SEVERITIES)}
    lines = ["# promptlint", "", "Findings: " + ", ".join(f"{k} {v}" for k, v in counts.items() if v), "",
             "| Rule | Severity | Where | Issue | Detail |", "|---|---|---|---|---|"]
    order = {s: i for i, s in enumerate(reversed(SEVERITIES))}
    for f in sorted(findings, key=lambda f: (order[f.severity], f.where, f.rule)):
        d = f.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {f.rule} | {f.severity} | {f.where} | {f.title} | `{d}` |")
    lines += ["", "## How to fix", ""]
    seen = set()
    for f in findings:
        if f.rule not in seen:
            seen.add(f.rule)
            lines.append(f"- **{f.rule}**: {f.fix}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="promptlint", description=__doc__)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--untrusted", action="append", default=[], help="variable name that holds untrusted text")
    ap.add_argument("--trusted", action="append", default=[], help="variable name that is always safe")
    ap.add_argument("--escape-filter", action="append", default=[], help="extra filter name that escapes content")
    ap.add_argument("--style", choices=["auto", "jinja", "format"], default="auto")
    ap.add_argument("--md")
    ap.add_argument("--json")
    ap.add_argument("--fail-on", choices=list(SEVERITIES) + ["none"], default="high")
    a = ap.parse_args(argv)
    pol = Policy(untrusted=set(a.untrusted), trusted=set(a.trusted))
    pol.escape_filters |= set(a.escape_filter)
    try:
        findings = [f for path in iter_files(a.paths) for f in lint_file(path, pol, a.style)]
    except (FileNotFoundError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = to_markdown(findings)
    if a.md:
        open(a.md, "w", encoding="utf-8").write(md)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps([f.to_dict() for f in findings], indent=2) + "\n")
    if not a.md and not a.json:
        print(md)
    if a.fail_on == "none":
        return 0
    return 1 if any(SEVERITIES.index(f.severity) >= SEVERITIES.index(a.fail_on) for f in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
