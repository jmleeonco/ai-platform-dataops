"""A small Markdown renderer for docs/POLICY.md (A-DO-POLICY, U317): headings, paragraphs, '-' and '1.' lists,
fenced code, pipe tables, `code`, **bold** and bare https links. Everything is HTML-escaped first, so the text cannot
inject markup or script (the CSP blocks inline script anyway)."""
from __future__ import annotations

import html
import re

_URL = re.compile(r"(https?://[^\s<>()\"']+)")


def inline(text: str) -> str:
    out, parts = [], re.split(r"(`[^`]*`)", text)
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) >= 2:
            out.append(f"<code>{html.escape(p[1:-1])}</code>")
            continue
        p = html.escape(p, quote=False)
        p = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", p)
        p = _URL.sub(lambda m: f'<a href="{m.group(1)}" target="_blank" rel="noopener">{m.group(1)}</a>', p)
        out.append(p)
    return "".join(out)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def render(md: str) -> tuple[str, list[tuple[str, str]]]:
    """(HTML, [(anchor, heading)] of the level-2 headings for a table of contents)."""
    lines, out, toc, i = md.splitlines(), [], [], 0
    para: list[str] = []

    def flush():
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(body))}</code></pre>")
        elif m := re.match(r"(#{1,4})\s+(.*)", s):
            flush()
            n, text = len(m.group(1)), m.group(2)
            anchor = f"s{len(toc) + 1}" if n == 2 else ""
            if n == 2:
                toc.append((anchor, text))
            out.append(f"<h{n}{f' id={chr(34)}{anchor}{chr(34)}' if anchor else ''}>{inline(text)}</h{n}>")
        elif s.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|?[\s:\-|]+\|?", lines[i + 1].strip()):
            flush()
            head = _cells(s)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append('<div class="table-wrap"><table><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows)
                       + "</table></div>")
            continue
        elif re.match(r"(-|\d+\.)\s+", s):
            flush()
            ordered = bool(re.match(r"\d+\.", s))
            items = []
            while i < len(lines) and re.match(r"(-|\d+\.)\s+", lines[i].strip()) \
                    and bool(re.match(r"\d+\.", lines[i].strip())) == ordered:
                items.append(re.sub(r"^(-|\d+\.)\s+", "", lines[i].strip()))
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(t)}</li>" for t in items) + f"</{tag}>")
            continue
        elif not s:
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return "\n".join(out), toc
