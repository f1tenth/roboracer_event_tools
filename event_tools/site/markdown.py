"""Markdown for the site, set up to give what kramdown gave the old Jekyll site.

markdown-it-py with the `gfm-like` preset, raw HTML allowed, typographic quotes on, and
no automatic links. Of markdown-it's other typographic replacements only those kramdown
makes are kept: `...` (ellipsis), `--` (en dash), `---` (em dash); `(c)`, `+-` and the
like stay as written. On top of that:

- a heading-level offset (`#` with offset 2 becomes a third-level heading);
- heading ids spelled as kramdown's GFM parser spells them, so existing links such as
  `rules.html#green-flag` keep working;
- the contents list, written as a line holding only `[[toc]]`, rendered like kramdown's
  (`<ul id="markdown-toc">`, nested by level, `id="markdown-toc-<slug>"` on each link);
- placeholders, expanded on the parsed text when values are given: as plain text, never
  inside code (event_tools.event.load.expand_markdown_tokens).

Everything here works on markdown-it's token stream; the renderer writes the HTML.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token

from ..event.load import expand_markdown_tokens

__all__ = ["render", "render_inline", "render_list_items", "is_bullet_list", "heading_id",
           "TOC_MARKER"]

TOC_MARKER = "[[toc]]"

# kramdown (GFM parser): lowercase, drop every character that is not a word character,
# hyphen, space or tab, then spaces and tabs become hyphens.
_NON_WORD = re.compile(r"[^\w\- \t]")


_TYPOGRAPHY_RE = re.compile(r"---|--|\.\.\.")
_TYPOGRAPHY = {"---": "\u2014", "--": "\u2013", "...": "\u2026"}


def _kramdown_typography(state: StateCore) -> None:
    """The typographic symbols kramdown makes: em dash, en dash, ellipsis."""
    if not state.md.options.typographer:
        return
    for tok in state.tokens:
        if tok.type != "inline" or not tok.children:
            continue
        in_autolink = 0
        for child in tok.children:
            if child.type == "link_open" and child.info == "auto":
                in_autolink += 1
            elif child.type == "link_close" and child.info == "auto":
                in_autolink -= 1
            elif child.type == "text" and not in_autolink:
                child.content = _TYPOGRAPHY_RE.sub(lambda m: _TYPOGRAPHY[m.group(0)], child.content)


def _placeholders(state: StateCore) -> None:
    values = state.env.get("placeholders") if isinstance(state.env, dict) else None
    if values:
        expand_markdown_tokens(state.tokens, values)


def _parser() -> MarkdownIt:
    md = MarkdownIt("gfm-like", {"html": True, "linkify": False, "typographer": True})
    md.disable(["linkify", "replacements"])  # linkify: the core and the inline rule share the name
    md.enable("smartquotes")
    md.core.ruler.before("smartquotes", "kramdown_typography", _kramdown_typography)
    # After the typography, so values are inserted exactly as they are.
    md.core.ruler.before("text_join", "placeholders", _placeholders)
    return md


_MD = _parser()


def heading_id(raw_text: str, counter: Counter) -> str:
    """The id kramdown gives a heading with this raw text; repeats get -1, -2, ..."""
    slug = _NON_WORD.sub("", raw_text.lower()).replace(" ", "-").replace("\t", "-")
    counter[slug] += 1
    if counter[slug] > 1:
        slug = f"{slug}-{counter[slug] - 1}"
    return slug


@dataclass
class _Entry:
    level: int
    slug: str
    label: list[Token]                       # inline tokens of the heading, links unwrapped
    children: list["_Entry"] = field(default_factory=list)


def _label_tokens(inline: Token) -> list[Token]:
    """The heading's inline content for a contents entry: links unwrapped, as kramdown does."""
    return [t for t in (inline.children or []) if t.type not in ("link_open", "link_close")]


def _toc_tree(entries: list[_Entry]) -> list[_Entry]:
    """Nest the headings by level the way kramdown's generate_toc_tree does."""
    roots: list[_Entry] = []
    stack: list[_Entry] = []
    for entry in entries:
        while stack and stack[-1].level >= entry.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(entry)
        stack.append(entry)
    return roots


def _toc_tokens(roots: list[_Entry]) -> list[Token]:
    """Token stream of the contents list (a tight bullet list of links)."""
    out: list[Token] = []

    def emit_list(entries: list[_Entry], level: int, top: bool) -> None:
        ul = Token("bullet_list_open", "ul", 1, markup="-", block=True, level=level)
        if top:
            ul.attrSet("id", "markdown-toc")
        out.append(ul)
        for e in entries:
            out.append(Token("list_item_open", "li", 1, markup="-", block=True, level=level + 1))
            out.append(Token("paragraph_open", "p", 1, block=True, hidden=True, level=level + 2))
            link = Token("link_open", "a", 1)
            link.attrSet("href", f"#{e.slug}")
            link.attrSet("id", f"markdown-toc-{e.slug}")
            inline = Token("inline", "", 0, block=True, level=level + 3, content="",
                           children=[link, *e.label, Token("link_close", "a", -1)])
            out.append(inline)
            out.append(Token("paragraph_close", "p", -1, block=True, hidden=True, level=level + 2))
            if e.children:
                emit_list(e.children, level + 2, False)
            out.append(Token("list_item_close", "li", -1, block=True, level=level + 1))
        out.append(Token("bullet_list_close", "ul", -1, block=True, level=level))

    if roots:
        emit_list(roots, 0, True)
    return out


def _is_marker(tokens: list[Token], i: int) -> bool:
    return (tokens[i].type == "paragraph_open" and i + 2 < len(tokens)
            and tokens[i + 1].type == "inline" and tokens[i + 1].content.strip() == TOC_MARKER
            and tokens[i + 2].type == "paragraph_close")


def _env(values: dict[str, str] | None) -> dict:
    return {"placeholders": values} if values else {}


def render(text: str, offset: int = 0, toc: bool = False, values: dict[str, str] | None = None) -> str:
    """Markdown -> HTML.

    offset: added to every heading level (capped at 6).
    toc: replace the first line holding only [[toc]] with the contents list of all the
    headings. Without toc, such lines are dropped.
    values: placeholder name -> value; placeholders are expanded as plain text.
    Heading ids are spelled from the text as written, before placeholders are expanded.
    """
    tokens = _MD.parse(text or "", _env(values))
    counter: Counter = Counter()
    entries: list[_Entry] = []
    for i, tok in enumerate(tokens):
        if tok.type != "heading_open":
            continue
        level = min(6, int(tok.tag[1:]) + offset)
        inline, close = tokens[i + 1], tokens[i + 2]
        tok.tag = close.tag = f"h{level}"
        slug = heading_id(inline.content, counter)
        tok.attrSet("id", slug)
        entries.append(_Entry(level, slug, _label_tokens(inline)))

    out: list[Token] = []
    placed = False
    i = 0
    while i < len(tokens):
        if _is_marker(tokens, i):
            if toc and not placed:
                out += _toc_tokens(_toc_tree(entries))
                placed = True
            i += 3
            continue
        out.append(tokens[i])
        i += 1
    return _MD.renderer.render(out, _MD.options, {})


def render_inline(text: str, values: dict[str, str] | None = None) -> str:
    """Markdown of one paragraph's content -> HTML without the paragraph wrapper."""
    return _MD.renderInline(text or "", _env(values))


def _blocks(tokens: list[Token]) -> list[tuple[int, int]]:
    """(start, end) index ranges of the top-level blocks of a token stream."""
    ranges, start = [], None
    for i, tok in enumerate(tokens):
        if tok.level == 0 and tok.nesting >= 0 and start is None:
            start = i
        if tok.level == 0 and tok.nesting <= 0:
            ranges.append((start, i + 1))
            start = None
    return ranges


def is_bullet_list(text: str) -> bool:
    """True when the Markdown is exactly one bullet list."""
    tokens = _MD.parse(text or "")
    blocks = _blocks(tokens)
    return len(blocks) == 1 and tokens[0].type == "bullet_list_open"


def render_list_items(text: str, values: dict[str, str] | None = None) -> str:
    """The <li> items of Markdown that is one bullet list, without the list around them.

    Used to continue a list the page itself starts. Text that is not one bullet list is
    rendered whole.
    """
    tokens = _MD.parse(text or "", _env(values))
    if not is_bullet_list(text):
        return _MD.renderer.render(tokens, _MD.options, {})
    return _MD.renderer.render(tokens[1:-1], _MD.options, {})
