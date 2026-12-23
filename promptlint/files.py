"""Find prompt templates in files: template files, YAML/JSON message files and Python constants."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

from .rules import Finding, Policy, lint
from .segments import ParseError, parse

TEMPLATE_EXT = {".j2", ".jinja", ".jinja2", ".prompt", ".tmpl", ".txt", ".md"}
DATA_EXT = {".yaml", ".yml", ".json"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "site-packages"}
_PY_NAME = re.compile(r"(?i)(prompt|template|instructions?)$")


def _messages(obj):
    """Return a list of (label, role, content) from common prompt-file shapes, or None."""
    if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
        obj = obj["messages"]
    if isinstance(obj, list) and obj and all(isinstance(m, dict) and "content" in m for m in obj):
        return [(f"messages[{i}]", str(m.get("role", "user")), m["content"]) for i, m in enumerate(obj)
                if isinstance(m["content"], str)]
    return None


def lint_messages(msgs, where: str, policy: Policy, style: str) -> list[Finding]:
    whole = "\n".join(c for _, _, c in msgs)
    out: list[Finding] = []
    for n, (label, role, content) in enumerate(msgs):
        try:
            seg = parse(content, style)
        except ParseError as e:
            out.append(Finding("PT00", "info", f"{where}#{label}", "Could not parse template", str(e), "Fix the syntax."))
            continue
        out += lint(seg, f"{where}#{label}({role})", policy, role, whole_text=whole,
                    check_tail=(n == len(msgs) - 1))
    return out


def lint_text(text: str, where: str, policy: Policy, style: str = "auto") -> list[Finding]:
    try:
        return lint(parse(text, style), where, policy)
    except ParseError as e:
        return [Finding("PT00", "info", where, "Could not parse template", str(e), "Fix the syntax.")]


def lint_file(path: Path, policy: Policy, style: str = "auto") -> list[Finding]:
    text = path.read_text(encoding="utf-8", errors="replace")
    where = str(path)
    if path.suffix in DATA_EXT:
        try:
            obj = yaml.safe_load(text) if path.suffix != ".json" else json.loads(text)
        except (yaml.YAMLError, json.JSONDecodeError) as e:
            return [Finding("PT00", "info", where, "Could not parse file", str(e)[:200], "Fix the syntax.")]
        msgs = _messages(obj)
        if msgs is not None:
            return lint_messages(msgs, where, policy, style)
        out = []
        if isinstance(obj, dict):  # {name: "template"} or {name: {messages: [...]}}
            for k, v in obj.items():
                if isinstance(v, str) and ("{" in v):
                    out += lint_text(v, f"{where}#{k}", policy, style)
                elif (m := _messages(v)) is not None:
                    out += lint_messages(m, f"{where}#{k}", policy, style)
        return out
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            return [Finding("PT00", "info", where, "Could not parse file", str(e), "Fix the syntax.")]
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str):
                for t in node.targets:
                    if isinstance(t, ast.Name) and _PY_NAME.search(t.id):
                        found = lint_text(node.value.value, f"{where}#{t.id}", policy, style)
                        for f in found:  # make line numbers file-relative
                            if f.where.count(":") and f.where.rsplit(":", 1)[1].isdigit():
                                base, ln = f.where.rsplit(":", 1)
                                f.where = f"{base}:{node.lineno + int(ln) - 1}"
                        out += found
        return out
    return lint_text(text, where, policy, style)


def iter_files(paths: list[str]):
    for p in paths:
        pp = Path(p)
        if pp.is_dir():
            for f in sorted(pp.rglob("*")):
                if f.is_file() and not (set(f.parts) & SKIP_DIRS) and \
                        f.suffix in TEMPLATE_EXT | DATA_EXT | {".py"} and f.name.lower() != "readme.md":
                    yield f
        elif pp.is_file():
            yield pp
        else:
            raise FileNotFoundError(p)
