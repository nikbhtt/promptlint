"""Flatten a template into an ordered list of literal text and placeholders."""
from __future__ import annotations

import re
import string
from dataclasses import dataclass, field

from jinja2 import Environment, nodes
from jinja2.exceptions import TemplateSyntaxError


@dataclass
class Placeholder:
    name: str  # base variable, e.g. "doc" for {{ doc.text | e }}
    expr: str
    filters: list[str] = field(default_factory=list)
    line: int = 0
    in_control: bool = False  # used in include/extends/import or as a call target


@dataclass
class Segments:
    items: list[str | Placeholder]
    style: str

    @property
    def placeholders(self) -> list[Placeholder]:
        return [x for x in self.items if isinstance(x, Placeholder)]


class ParseError(ValueError):
    pass


def _base_name(node) -> str | None:
    while isinstance(node, (nodes.Getattr, nodes.Getitem)):
        node = node.node
    if isinstance(node, nodes.Name):
        return node.name
    return None


def _filters(node) -> tuple[list[str], nodes.Node]:
    fs = []
    while isinstance(node, nodes.Filter):
        fs.append(node.name)
        node = node.node
    return fs, node


_ENV = Environment()


def _names(node) -> list[str]:
    found = [node.name] if isinstance(node, nodes.Name) else []
    return sorted(set(found + [n.name for n in node.find_all(nodes.Name)]))


def _walk(node, out: list, src_lines: list[str], alias: dict[str, str] | None = None):
    alias = alias or {}
    if isinstance(node, nodes.For):
        src = _base_name(node.iter)
        inner = dict(alias)
        if src:
            for t in _names(node.target):
                inner[t] = alias.get(src, src)
        for child in node.body + node.else_:
            _walk(child, out, src_lines, inner)
        return
    if isinstance(node, nodes.Output):
        for child in node.nodes:
            if isinstance(child, nodes.TemplateData):
                out.append(child.data)
            else:
                fs, inner = _filters(child)
                name = _base_name(inner)
                if name is None:
                    # string concatenation, calls, conditionals: collect every Name inside
                    for n in sorted({alias.get(x, x) for x in _names(inner)}):
                        out.append(Placeholder(n, f"<expression using {n}>", fs, child.lineno))
                    continue
                expr = src_lines[child.lineno - 1].strip() if 0 < child.lineno <= len(src_lines) else name
                out.append(Placeholder(alias.get(name, name), expr, fs, child.lineno))
        return
    if isinstance(node, (nodes.Include, nodes.Extends, nodes.Import, nodes.FromImport)):
        for n in _names(node.template):
            n = alias.get(n, n)
            out.append(Placeholder(n, f"template name from {n}", [], node.lineno, True))
        return
    for child in node.iter_child_nodes():
        _walk(child, out, src_lines, alias)


def parse_jinja(text: str) -> Segments:
    try:
        tree = _ENV.parse(text)
    except TemplateSyntaxError as e:
        raise ParseError(f"line {e.lineno}: {e.message}") from e
    out: list = []
    _walk(tree, out, text.splitlines())
    return Segments(out, "jinja")


def parse_format(text: str) -> Segments:
    """Python str.format / f-string style: {name}, {name.attr}, {name!r:>10}."""
    out: list = []
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as e:
        raise ParseError(str(e)) from e
    line = 1
    for literal, field_name, spec, conv in parsed:
        if literal:
            out.append(literal)
            line += literal.count("\n")
        if field_name is not None and field_name != "":
            base = re.split(r"[.\[]", field_name, maxsplit=1)[0]
            out.append(Placeholder(base, "{" + field_name + "}", [], line))
    return Segments(out, "format")


def detect_style(text: str) -> str:
    if "{{" in text or "{%" in text:
        return "jinja"
    if re.search(r"(?<!\{)\{[A-Za-z_][A-Za-z0-9_.\[\]]*(![rsa])?(:[^{}]*)?\}(?!\})", text):
        return "format"
    return "jinja"


def parse(text: str, style: str = "auto") -> Segments:
    style = detect_style(text) if style == "auto" else style
    return parse_jinja(text) if style == "jinja" else parse_format(text)
