"""Smaller CSS and JS for phones (Brian, 2026-12-22: "publish when you think best"): the files on disk keep their
comments and indentation (people and tests read them); what is sent leaves both out. Nothing is renamed or rewritten, so
the code runs the same: line breaks stay, and text inside quotes, `template strings` and /patterns/ is never touched."""

from __future__ import annotations

import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles

TYPES = {".css": "text/css", ".js": "text/javascript"}

_CSS = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|url\([^)"']*\))|/\*.*?\*/""", re.DOTALL)
_WORD = re.compile(r"[\w$-]")

_JS = re.compile(r"""
    (?P<line>//[^\n]*) | (?P<block>/\*.*?\*/)
  | (?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<word>[\w$]+) | (?P<space>[ \t\r]+) | (?P<nl>\n) | (?P<other>.)""", re.DOTALL | re.VERBOSE)
_REGEX = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
# After one of these a "/" starts a /pattern/; after anything else (a name, a number, a closing bracket) it divides.
_BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "await", "yield"}


def css(text: str) -> str:
    def cut(m: re.Match) -> str:
        if m.group(1):
            return m.group(1)
        a, b = text[m.start() - 1:m.start()], text[m.end():m.end() + 1]
        return " " if _WORD.match(a or " ") and _WORD.match(b or " ") else ""   # a/**/b never becomes ab
    # Text in quotes never spans lines in CSS (except after a backslash), so trimming each line is safe.
    out = _CSS.sub(cut, text)
    if "\\\n" in out:
        return out
    return "\n".join(s for s in (ln.strip() for ln in out.split("\n")) if s) + "\n"


def _template(text: str, i: int) -> int:
    """The end of the `template string` that starts at i, with any ${code} (and templates inside it)."""
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1
        elif text.startswith("${", i):
            i, depth = i + 2, 1
            while i < len(text) and depth:
                c = text[i]
                if c == "`":
                    i = _template(text, i)
                    continue
                if c in "\"'":
                    m = _JS.match(text, i)
                    i = m.end()
                    continue
                depth += (c == "{") - (c == "}")
                i += 1
        else:
            i += 1
    raise ValueError("a template string never ends")


def js(text: str) -> str:
    out: list[str] = []   # what is sent
    line_start, last, i = True, "", 0   # last: the last piece of code, to tell a /pattern/ from a division
    while i < len(text):
        c = text[i]
        if c == "`":
            end = _template(text, i)
            piece, line_start = text[i:end], False
            out.append(piece)
            last, i = "`", end
            continue
        if c == "/" and text[i:i + 2] not in ("//", "/*") and (last in _BEFORE_REGEX or last in tuple("(,=:[!&|?{};+-*%~^<>") or not last):
            m = _REGEX.match(text, i)
            if m:
                out.append(m.group())
                last, line_start, i = "/x/", False, m.end()
                continue
        m = _JS.match(text, i)
        kind, piece, i = m.lastgroup, m.group(), m.end()
        if kind == "line":
            continue
        if kind == "block":
            if "\n" in piece:   # it counted as a line break
                kind, piece = "nl", "\n"
            else:
                kind, piece = "space", " "
        if kind == "nl":
            while out and out[-1] == " ":
                out.pop()
            if not line_start:
                out.append("\n")
            line_start = True
        elif kind == "space":
            if not line_start and out and out[-1] != " ":
                out.append(" ")
        else:
            out.append(piece)
            last, line_start = piece, False
    return "".join(out)


@lru_cache(maxsize=64)
def _made(path: str, _stamp: tuple[int, int]) -> tuple[bytes, str]:
    text = Path(path).read_text(encoding="utf-8")
    kind = os.path.splitext(path)[1]
    if not path.endswith(".min.js"):
        text = css(text) if kind == ".css" else js(text)
    body = text.encode()
    return body, f'"{hashlib.sha256(body).hexdigest()[:20]}"'


class LeanStatic(StaticFiles):
    """The static files, with .css and .js sent in their smaller form (made once, kept in memory)."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        kind = os.path.splitext(str(full_path))[1]
        if kind not in TYPES or status_code != 200:
            return super().file_response(full_path, stat_result, scope, status_code)
        body, etag = _made(str(full_path), (stat_result.st_mtime_ns, stat_result.st_size))
        response = Response(body, media_type=TYPES[kind], headers={"etag": etag})
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response
