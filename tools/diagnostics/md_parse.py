# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "markdown-it-py>=3.0,<4.0",
# ]
# ///
"""Shared Markdown parser for link, anchor, section-link and budget checks.

Route C layered dependency design:
- Prefers ``markdown-it-py`` (version >=3.0,<4.0, CommonMark + GFM tables)
  typically executed via ``uv run --script`` using PEP 723 inline metadata so
  the host repository's ``.venv`` and ``pyproject.toml`` remain untouched.
- In a bare environment without ``uv`` or ``markdown-it-py``, falls back to a
  conservative stdlib parser and explicitly reports ``parser=fallback-regex``
  (callers in ``--strict`` or CI mode fail loudly instead of silently passing).
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib.metadata
import os
import re
import unicodedata


def _check_markdown_it_compatible() -> bool:
    if os.environ.get("REPO_MD_FORCE_FALLBACK") == "1":
        return False
    try:
        ver_str = importlib.metadata.version("markdown-it-py")
        major = int(ver_str.split(".", 1)[0])
        if major != 3:
            return False
    except Exception:
        return False
    try:
        from markdown_it import MarkdownIt as _MD  # noqa: F401

        return True
    except ImportError:
        return False


_HAS_MARKDOWN_IT = _check_markdown_it_compatible()
if _HAS_MARKDOWN_IT:
    from markdown_it import MarkdownIt  # type: ignore[import-not-found]
else:
    MarkdownIt = None  # type: ignore[assignment]

FENCE_LINE = re.compile(r"^\s*(`{3,}|~{3,})")
FENCE_RE = re.compile(r"^(?P<indent> {0,3})(?P<marker>`{3,}|~{3,})(?P<info>.*)$")
HTML_COMMENT_START = re.compile(r"^ {0,3}<!--")
ATX_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
HTML_ANCHOR = re.compile(r"""<a\b[^>]*(?:\bid|\bname)=(["'])((?:(?!\1).)+)\1""", re.I)
HTML_LINK = re.compile(r"""\b(?:href|src)=(["'])((?:(?!\1).)+)\1""", re.I)
REF_DEF_LINE = re.compile(r"""^\s{0,3}\[([^\]]+)\]:\s*(\S+)(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*$""")
REF_USE_RE = re.compile(r"!?\[([^\]]+)\]\[([^\]]*)\]")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_TAG_RE = re.compile(r"<[^>]+>")
TABLE_SEP_LINE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
PAREN_SUFFIX_RE = re.compile(r"(?:\s*[（(][^）)]*[）)])+\s*$")


@dataclass(frozen=True)
class MdLink:
    target: str
    label: str
    lineno: int
    is_image: bool = False


def get_parser_backend() -> str:
    return "markdown-it-py" if _HAS_MARKDOWN_IT else "fallback-regex"


def is_fallback_parser() -> bool:
    return not _HAS_MARKDOWN_IT


def is_effective_strict(strict: bool) -> bool:
    """Strict mode is active when ``--strict`` is passed or ``CI`` env is truthy."""
    if strict:
        return True
    return os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}


def require_full_parser(tool_name: str) -> None:
    """Raise ``RuntimeError`` when full CommonMark parser is unavailable in strict/CI mode."""
    if is_fallback_parser():
        raise RuntimeError(
            f"{tool_name}: strict/CI mode requires markdown-it-py>=3.0,<4.0 "
            f"(currently parser={get_parser_backend()}). Install uv or markdown-it-py>=3.0,<4.0."
        )


def _make_md():
    assert MarkdownIt is not None
    return MarkdownIt("commonmark").enable("table")


def iter_fenced_blocks(text: str):
    """Yield (1-based opening line, info string, dedented body) for Markdown fences."""
    if _HAS_MARKDOWN_IT:
        for token in _make_md().parse(text):
            if token.type == "fence":
                yield token.map[0] + 1, token.info, token.content
        return

    start = 0
    marker = info = ""
    indent = 0
    body: list[str] = []
    in_comment = False
    for lineno, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if not start and (in_comment or HTML_COMMENT_START.match(line)):
            in_comment = "-->" not in line
            continue
        fence = FENCE_RE.match(line)
        if not start:
            if fence:
                padding, candidate, suffix = fence.groups()
                if candidate[0] == "~" or "`" not in suffix:
                    start, marker, info, indent = lineno, candidate, suffix, len(padding)
        elif fence and fence["marker"].startswith(marker) and not fence["info"].strip(" \t"):
            yield start, info, "\n".join(body)
            start = 0
            body.clear()
        else:
            padding = len(line) - len(line.lstrip(" "))
            body.append(line[min(indent, padding):])
    if start:
        yield start, info, "\n".join(body)


def github_slug(heading: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unicodedata.normalize("NFKC", text).strip().lower()
    out: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in (" ", "-"):
            out.append("-")
        elif ch == "_" or cat[0] in ("L", "N"):
            out.append(ch)
    return "".join(out)


def _strip_inline_code(line: str) -> str:
    """Replace inline code spans with spaces of equal length."""
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            ticks = line[i:j]
            close = line.find(ticks, j)
            if close != -1:
                out.append(" " * (close + len(ticks) - i))
                i = close + len(ticks)
                continue
        out.append(line[i])
        i += 1
    return "".join(out)


def _iter_non_code_lines(text: str):
    """Yield ``(lineno, line)`` outside fenced code blocks."""
    in_fence = False
    fence_char = ""
    fence_len = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        m_fence = FENCE_LINE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        yield lineno, line


def _scan_inline_md_links(line: str, lineno: int) -> list[MdLink]:
    links: list[MdLink] = []
    cleaned = _strip_inline_code(line)
    i = 0
    n = len(cleaned)
    while i < n:
        if cleaned[i] == "\\" and i + 1 < n:
            i += 2
            continue
        is_image = cleaned[i] == "!" and i + 1 < n and cleaned[i + 1] == "["
        if cleaned[i] == "[" or is_image:
            start = i + 1 if is_image else i
            depth = 1
            j = start + 1
            while j < n and depth > 0:
                if cleaned[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if cleaned[j] == "[":
                    depth += 1
                elif cleaned[j] == "]":
                    depth -= 1
                j += 1
            if depth != 0:
                i += 1
                continue
            label = line[start + 1 : j - 1]
            if j < n and cleaned[j] == "(":
                k = j + 1
                while k < n and cleaned[k].isspace():
                    k += 1
                if k < n and cleaned[k] == "<":
                    end_ang = cleaned.find(">", k + 1)
                    if end_ang != -1:
                        target = line[k + 1 : end_ang].strip()
                        close_p = cleaned.find(")", end_ang + 1)
                        if close_p != -1:
                            links.append(MdLink(target=target, label=label, lineno=lineno, is_image=is_image))
                            i = close_p + 1
                            continue
                p_depth = 1
                dest_start = k
                dest_end = -1
                while k < n and p_depth > 0:
                    if cleaned[k] == "\\" and k + 1 < n:
                        k += 2
                        continue
                    if cleaned[k] == "(":
                        p_depth += 1
                    elif cleaned[k] == ")":
                        p_depth -= 1
                        if p_depth == 0:
                            if dest_end == -1:
                                dest_end = k
                            break
                    elif cleaned[k].isspace() and p_depth == 1 and dest_end == -1:
                        dest_end = k
                    k += 1
                if p_depth == 0 and dest_end >= dest_start:
                    target = line[dest_start:dest_end].strip()
                    if target:
                        links.append(MdLink(target=target, label=label, lineno=lineno, is_image=is_image))
                    i = k + 1
                    continue
        i += 1
    return links


def extract_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}

    if _HAS_MARKDOWN_IT and MarkdownIt is not None:
        tokens = _make_md().parse(text)
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok.type == "heading_open" and idx + 1 < len(tokens):
                inline_tok = tokens[idx + 1]
                base = github_slug(inline_tok.content)
                if base:
                    c = counts.get(base, 0)
                    counts[base] = c + 1
                    anchors.add(base if c == 0 else f"{base}-{c}")
            elif tok.type in ("html_block", "html_inline"):
                for m in HTML_ANCHOR.finditer(tok.content):
                    anchors.add(m.group(2).strip())
            elif tok.type == "inline" and tok.children:
                for child in tok.children:
                    if child.type == "html_inline":
                        for m in HTML_ANCHOR.finditer(child.content):
                            anchors.add(m.group(2).strip())
            idx += 1
        return anchors

    for _lineno, line in _iter_non_code_lines(text):
        cleaned = _strip_inline_code(line)
        for match in HTML_ANCHOR.finditer(cleaned):
            anchors.add(match.group(2).strip())
        m_head = ATX_HEADING.match(line)
        if m_head:
            base = github_slug(m_head.group(2))
            if not base:
                continue
            c = counts.get(base, 0)
            counts[base] = c + 1
            anchors.add(base if c == 0 else f"{base}-{c}")
    return anchors


def _extract_links_from_tokens(tokens: list) -> list[MdLink]:
    links: list[MdLink] = []
    for tok in tokens:
        lineno = (tok.map[0] + 1) if tok.map else 1
        if tok.type == "html_block":
            for m in HTML_LINK.finditer(tok.content):
                links.append(MdLink(target=m.group(2).strip(), label="", lineno=lineno))
        elif tok.type == "inline" and tok.children:
            open_hrefs: list[tuple[str, list[str]]] = []
            for child in tok.children:
                if child.type == "link_open":
                    href = str(child.attrGet("href") or "").strip()
                    open_hrefs.append((href, []))
                elif child.type == "link_close" and open_hrefs:
                    href, parts = open_hrefs.pop()
                    if href:
                        links.append(MdLink(target=href, label="".join(parts), lineno=lineno))
                elif child.type == "image":
                    src = str(child.attrGet("src") or "").strip()
                    if src:
                        links.append(MdLink(target=src, label=child.content, lineno=lineno, is_image=True))
                elif child.type == "html_inline":
                    for m in HTML_LINK.finditer(child.content):
                        links.append(MdLink(target=m.group(2).strip(), label="", lineno=lineno))
                elif child.type in ("text", "code_inline") and open_hrefs:
                    open_hrefs[-1][1].append(child.content)
    return links


def extract_links(text: str) -> list[MdLink]:
    if _HAS_MARKDOWN_IT and MarkdownIt is not None:
        env: dict = {}
        tokens = _make_md().parse(text, env)
        links = _extract_links_from_tokens(tokens)
        # Also include unused reference-style link definitions so dead targets don't slip through
        for lineno, line in _iter_non_code_lines(text):
            m_ref = REF_DEF_LINE.match(line)
            if m_ref:
                target = m_ref.group(2).strip().strip("<>")
                if target and not any(item.target == target for item in links):
                    links.append(MdLink(target=target, label=m_ref.group(1), lineno=lineno))
        return links

    links: list[MdLink] = []
    ref_defs: dict[str, tuple[str, int]] = {}
    non_code = list(_iter_non_code_lines(text))
    for lineno, line in non_code:
        m_ref = REF_DEF_LINE.match(line)
        if m_ref:
            key = m_ref.group(1).strip().lower()
            target = m_ref.group(2).strip().strip("<>")
            ref_defs[key] = (target, lineno)
            links.append(MdLink(target=target, label=m_ref.group(1), lineno=lineno))

    for lineno, line in non_code:
        if REF_DEF_LINE.match(line):
            continue
        links.extend(_scan_inline_md_links(line, lineno))
        cleaned = _strip_inline_code(line)
        for m_use in REF_USE_RE.finditer(cleaned):
            ref_key = (m_use.group(2) or m_use.group(1)).strip().lower()
            if ref_key in ref_defs:
                links.append(MdLink(target=ref_defs[ref_key][0], label=m_use.group(1), lineno=lineno))
        for m in HTML_LINK.finditer(cleaned):
            links.append(MdLink(target=m.group(2).strip(), label="", lineno=lineno))
    return links


def _normalize_heading_name(raw_heading: str) -> str:
    return PAREN_SUFFIX_RE.sub("", raw_heading.strip()).strip().lower()


def extract_section_links(text: str, section_aliases: set[str]) -> list[MdLink]:
    """Parse the full document once and return links inside matching sections.

    Preserves full-document reference definitions (e.g. ``[exp][run]`` + bottom
    ``[run]: ...``) and multiline inline links, and terminates an active section
    as soon as any heading of equal or higher level appears (e.g. ``#`` or ``##``).
    """
    norm_aliases = {a.strip().lower() for a in section_aliases}

    if _HAS_MARKDOWN_IT and MarkdownIt is not None:
        env: dict = {}
        tokens = _make_md().parse(text, env)
        active_level: int | None = None
        selected: list = []
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok.type == "heading_open" and idx + 1 < len(tokens):
                level = int(tok.tag[1]) if tok.tag.startswith("h") and tok.tag[1:].isdigit() else 2
                title = tokens[idx + 1].content
                norm = _normalize_heading_name(title)
                if active_level is not None:
                    if level <= active_level:
                        active_level = level if norm in norm_aliases else None
                elif norm in norm_aliases:
                    active_level = level
                idx += 3  # skip heading_open, inline, heading_close
                continue
            if active_level is not None:
                selected.append(tok)
            idx += 1
        return _extract_links_from_tokens(selected)

    # Full-document fallback preserving reference definitions and heading hierarchy
    non_code = list(_iter_non_code_lines(text))
    ref_defs: dict[str, str] = {}
    for _lineno, line in non_code:
        m_ref = REF_DEF_LINE.match(line)
        if m_ref:
            ref_defs[m_ref.group(1).strip().lower()] = m_ref.group(2).strip().strip("<>")

    active_level = None
    hits: list[MdLink] = []
    for lineno, line in non_code:
        m_head = ATX_HEADING.match(line)
        if m_head:
            level = len(m_head.group(1))
            norm = _normalize_heading_name(m_head.group(2))
            if active_level is not None:
                if level <= active_level:
                    active_level = level if norm in norm_aliases else None
            elif norm in norm_aliases:
                active_level = level
            continue
        if active_level is None or REF_DEF_LINE.match(line):
            continue
        hits.extend(_scan_inline_md_links(line, lineno))
        cleaned = _strip_inline_code(line)
        for m_use in REF_USE_RE.finditer(cleaned):
            ref_key = (m_use.group(2) or m_use.group(1)).strip().lower()
            if ref_key in ref_defs:
                hits.append(MdLink(target=ref_defs[ref_key], label=m_use.group(1), lineno=lineno))
        for m in HTML_LINK.finditer(cleaned):
            hits.append(MdLink(target=m.group(2).strip(), label="", lineno=lineno))
    return hits


def _strip_link_destinations_from_line(line: str) -> str:
    if REF_DEF_LINE.match(line) or TABLE_SEP_LINE.match(line):
        return ""
    cleaned = _strip_inline_code(line)
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if cleaned[i] == " " and line[i] != " ":
            out.append(line[i])
            i += 1
            continue
        is_image = cleaned[i] == "!" and i + 1 < n and cleaned[i + 1] == "["
        if cleaned[i] == "[" or is_image:
            start = i + 1 if is_image else i
            depth = 1
            j = start + 1
            while j < n and depth > 0:
                if cleaned[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if cleaned[j] == "[":
                    depth += 1
                elif cleaned[j] == "]":
                    depth -= 1
                j += 1
            if depth == 0 and j < n and cleaned[j] == "(":
                k = j + 1
                p_depth = 1
                while k < n and p_depth > 0:
                    if cleaned[k] == "\\" and k + 1 < n:
                        k += 2
                        continue
                    if cleaned[k] == "(":
                        p_depth += 1
                    elif cleaned[k] == ")":
                        p_depth -= 1
                    k += 1
                if p_depth == 0:
                    out.append(line[start + 1 : j - 1])
                    i = k
                    continue
        out.append(line[i])
        i += 1
    res = "".join(out)
    # Strip GFM table border pipes on table rows and raw HTML tags (keeping inner visible text)
    if "|" in res and res.strip().startswith("|") and res.strip().endswith("|"):
        res = res.replace("|", " ")
    res = HTML_TAG_RE.sub("", res)
    return res


def visible_non_whitespace_count(text: str) -> tuple[int, int]:
    """Return ``(visible_non_ws_chars, raw_non_ws_chars)``.

    Counts rendered visible text in headings, prose, GFM tables, link labels and
    code blocks while excluding HTML comments/tags, Markdown table pipe/separator
    syntax, reference-link definitions, and inline link destinations ``(url)``.
    """
    raw_count = sum(1 for ch in text if not ch.isspace())

    if _HAS_MARKDOWN_IT and MarkdownIt is not None:
        tokens = _make_md().parse(text)
        chunks: list[str] = []
        for tok in tokens:
            if tok.type in ("fence", "code_block"):
                chunks.append(tok.content)
            elif tok.type == "html_block":
                stripped = HTML_TAG_RE.sub("", HTML_COMMENT_RE.sub("", tok.content))
                chunks.append(stripped)
            elif tok.type == "inline" and tok.children:
                for child in tok.children:
                    if child.type in ("text", "code_inline", "image"):
                        chunks.append(child.content)
                    elif child.type == "html_inline":
                        stripped = HTML_TAG_RE.sub("", HTML_COMMENT_RE.sub("", child.content))
                        chunks.append(stripped)
        visible = sum(1 for ch in "".join(chunks) if not ch.isspace())
        return visible, raw_count

    no_comments = HTML_COMMENT_RE.sub("", text)
    visible_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in no_comments.splitlines():
        m_fence = FENCE_LINE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            visible_lines.append(line)
        else:
            visible_lines.append(_strip_link_destinations_from_line(line))
    visible = sum(1 for ch in "\n".join(visible_lines) if not ch.isspace())
    return visible, raw_count
