"""Read-only file previews shared by every connector and client."""

import asyncio
import json
import re
import shlex
from itertools import groupby
from pathlib import Path

import nh3
from markdownify import markdownify
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
from pygments.token import Comment, Generic, Keyword, Name, Number, Operator, String
from pygments.util import ClassNotFound

from . import file_reader, ssh


async def preview(alias: str | None, workspace: str, path: str):
    if not workspace or not path or len(path) > 4096 or any(ord(c) < 32 for c in path + workspace):
        raise ValueError("Choose a file inside the thread workspace.")
    if alias is None:
        result = await asyncio.to_thread(file_reader.read, workspace, path)
    else:
        script = Path(file_reader.__file__).read_text()
        command = shlex.join(["python3", "-I", "-S", "-c", script, workspace, path])
        output = await ssh.command(alias, command)
        try:
            result = json.loads(output)
        except ValueError as error:
            raise ssh.SshError("The host returned an invalid file preview.") from error
    if "error" in result:
        raise ValueError(result["error"])
    return await asyncio.to_thread(render, result["path"], result["source"])


def lexer_for(path: Path, source: str):
    # Extensions shared by R/REBOL and Prolog/Perl need explicit disambiguation.
    ext = path.suffix.lower()
    if ext == ".r":
        return get_lexer_by_name("r")
    if ext in {".prolog", ".plg", ".pro"} or (
        ext == ".pl" and re.search(r"(?m)^(?:%|\?-)|:-|\)\.\s*$", source)
    ):
        return get_lexer_by_name("prolog")
    try:
        return get_lexer_for_filename(path.name, source)
    except ClassNotFound:
        return get_lexer_by_name("text")


def role(token):
    if token in Comment:
        return "comment"
    if token in String:
        return "string"
    if token in Number or token in Keyword.Constant:
        return "number"
    if token in Keyword.Type or token in Name.Class or token in Name.Tag:
        return "type"
    if token in Keyword or token in Operator:
        return "keyword"
    if token in Name.Function or token in Name.Builtin or token in Name.Decorator:
        return "function"
    if token in Name or token in Generic.Heading:
        return "property"
    return None


def highlight(lexer, source):
    plain = [(None, source)]
    if len(source) > 128 * 1024 or any(len(line) > 4096 for line in source.splitlines()):
        return plain
    tokens = []
    parts = ((role(token), text) for _, token, text in lexer.get_tokens_unprocessed(source) if text)
    for ink, run in groupby(parts, key=lambda part: part[0]):
        tokens.append((ink, "".join(text for _, text in run)))
        if len(tokens) > 30000:
            return plain
    return tokens if "".join(text for _, text in tokens) == source else plain


# Keep CSS local to the sandboxed document, including imports and background URLs.
HTML_HEAD = """<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:where(body){margin:24px;font:16px/1.6 system-ui;overflow-wrap:anywhere;color:#243049}
:where(pre){overflow:auto;background:#f3f5fa;padding:1em;border-radius:8px}
:where(table){border-collapse:collapse}
:where(td,th){padding:6px 10px;border:1px solid #d6dce8}
</style>
"""


def render(name: str, source: str):
    path = Path(name)
    lexer = lexer_for(path, source)
    result = {
        "path": name,
        "language": "R" if path.suffix.lower() == ".r" else lexer.name,
        "tokens": highlight(lexer, source),
        "kind": "code",
    }
    if path.suffix.lower() in {".md", ".mdown", ".markdown", ".mdx", ".mkd"}:
        result.update(kind="markdown", language="Markdown")
    if path.suffix.lower() in {".html", ".htm", ".xhtml"}:
        # Static HTML only. Strip navigation and resource URLs as well as
        # scripts, event handlers, frames, forms and document-level redirects.
        html = nh3.clean(
            source,
            tags=nh3.ALLOWED_TAGS | {"main", "section", "style"},
            attributes={
                "*": {"class", "id", "style", "title"},
                "th": {"rowspan", "colspan"},
                "td": {"rowspan", "colspan"},
                "img": {"alt"},
            },
            clean_content_tags={"script", "title", "iframe", "object", "template"},
        )
        reader = markdownify(html, strip=["img"], heading_style="ATX")
        result.update(kind="html", html=HTML_HEAD + html, reader=reader)
    return result
