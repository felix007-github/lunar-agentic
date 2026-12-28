"""Anchor citations to source text without reserializing their surrounding HTML."""

import html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from lunar_ai.common.search.citations import EVIDENCE_CHUNK_TEXT_LIMIT

from lunar_api.common.errors import ServiceError

MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT = 120_000
VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
DROP = {
    "script",
    "iframe",
    "object",
    "template",
    "noscript",
    "textarea",
    "select",
    "button",
}
STRIP_TAGS = {"meta", "link", "base", "embed", "input", "form"}
BLOCKS = {
    "p",
    "div",
    "li",
    "td",
    "th",
    "blockquote",
    "pre",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "section",
    "article",
    "dt",
    "dd",
    "tr",
    "hr",
}
_SUPPLEMENTAL_SECTIONS = {
    "case_summary",
    "point_of_law",
    "pol_summary",
    "reference_sentences",
    "summary",
}
CSP = (
    "default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; "
    "img-src data:; font-src data:; connect-src 'none'; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'"
)


class Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.output = []
        self.blocked = []

    def handle_starttag(self, tag, attrs):
        if tag in DROP:
            self.blocked.append(tag)
            return
        if self.blocked or tag in STRIP_TAGS:
            return
        clean = []
        for name, value in attrs:
            if name.startswith("on") or name in {
                "srcdoc",
                "formaction",
                "action",
                "srcset",
                "ping",
                "autofocus",
                "contenteditable",
            }:
                continue
            if name in {"href", "src", "xlink:href", "background", "poster"} and value:
                url = re.sub(r"[\s\x00-\x1f\x7f]+", "", html.unescape(value)).lower()
                if ":" in url.split("/", 1)[0] and not url.startswith(
                    (
                        "https:",
                        "http:",
                        "mailto:",
                        "data:image/png;",
                        "data:image/jpeg;",
                        "data:image/gif;",
                        "data:image/webp;",
                    )
                ):
                    continue
            clean.append(
                " " + name + ("" if value is None else '="' + html.escape(value, quote=True) + '"')
            )
        self.output.append("<" + tag + "".join(clean) + ">")

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return
        if tag not in VOID and tag not in DROP and tag not in STRIP_TAGS:
            self.output.append("</" + tag + ">")

    def handle_startendtag(self, tag, attrs):
        if tag not in DROP:
            self.handle_starttag(tag, attrs)
            if tag not in VOID:
                self.handle_endtag(tag)

    def handle_data(self, value):
        if not self.blocked:
            self.output.append(value)

    def handle_entityref(self, name):
        self.handle_data("&" + name + ";")

    def handle_charref(self, name):
        self.handle_data("&#" + name + ";")

    def handle_decl(self, decl):
        if not self.blocked and decl.lower().startswith("doctype html"):
            self.output.append("<!DOCTYPE html>")

    def handle_comment(self, data):
        if not self.blocked:
            self.output.append("<!--" + data + "-->")


def sanitize(data: bytes) -> str:
    if not data or len(data) > MAX_BYTES:
        raise ServiceError(413, "请上传不超过 2 MB 的 HTML 文件。")
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ServiceError(400, "当前支持 UTF-8 HTML，请转换编码后上传。") from error
    if "\x00" in source or not re.search(r"<[a-zA-Z][^>]*>", source):
        raise ServiceError(400, "文件不是有效的 HTML 文档。")
    parser = Sanitizer()
    parser.feed(source)
    parser.close()
    if parser.blocked:
        raise ServiceError(400, "HTML 中存在未闭合的脚本、表单或嵌入标签，请修复后上传。")
    return "".join(parser.output)


@dataclass
class TextBlock:
    id: str
    text: str
    spans: list[tuple[int, int] | None] = field(repr=False)
    heading: bool = False
    supplemental: bool = False

    def parts(self, start, end):
        if not 0 <= start < end <= len(self.text):
            raise ServiceError(409, "候选引用的位置已失效。")
        if (
            start and self.spans[start] is not None and self.spans[start] == self.spans[start - 1]
        ) or (
            end < len(self.spans)
            and self.spans[end - 1] is not None
            and self.spans[end - 1] == self.spans[end]
        ):
            raise ServiceError(502, "候选引用截断了 HTML 字符实体，未生成标记。")
        parts = []
        for span in self.spans[start:end]:
            if span is None:
                continue
            if parts and parts[-1][1] >= span[0]:
                parts[-1] = (parts[-1][0], max(parts[-1][1], span[1]))
            else:
                parts.append(span)
        return parts


@dataclass
class _TableCell:
    header: bool
    blocks: list[TextBlock] = field(default_factory=list)

    @property
    def text(self):
        return " ".join(block.text for block in self.blocks)


@dataclass
class _TableRow:
    header_group: bool
    cells: list[_TableCell] = field(default_factory=list)


@dataclass
class _Table:
    valid: bool = True
    rows: list[_TableRow] = field(default_factory=list)

    def evidence(self):
        if not self.valid or len(self.rows) < 2:
            return
        header, *rows = self.rows
        if not header.cells or not (
            header.header_group or all(cell.header for cell in header.cells)
        ):
            return
        if any(row.header_group or len(row.cells) != len(header.cells) for row in rows):
            return
        labels = [cell.text for cell in header.cells]
        if not all(labels) or len(set(labels)) != len(labels):
            return
        header_flags = {block.supplemental for cell in header.cells for block in cell.blocks}
        if len(header_flags) != 1:
            return
        for row in rows:
            values = [cell.text for cell in row.cells]
            cells = [block for cell in row.cells for block in cell.blocks]
            if sum(bool(value) for value in values) < 2:
                continue
            if {block.supplemental for block in cells} != header_flags:
                continue
            text = "；".join(
                f"{label}：{value}" for label, value in zip(labels, values, strict=True) if value
            )
            if len(text) <= EVIDENCE_CHUNK_TEXT_LIMIT:
                yield cells[0].id, {"text": text, "cellBlockIds": [block.id for block in cells]}


class TextIndex(HTMLParser):
    def __init__(self, source, *, include_citations=False, include_table_evidence=False):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [match.end() for match in re.finditer("\n", source)]
        self.blocks: list[TextBlock] = []
        self.characters = []
        self.spans = []
        self.character_count = 0
        self.stack = []
        self.skipped = 0
        self.include_citations = include_citations
        self.heading = False
        self.supplemental = False
        self.include_table_evidence = include_table_evidence
        self.tables: list[_Table] = []
        self.block_cell = None
        self.existing = 0
        self.existing_ids = set()
        self.feed(source)
        self.close()
        self.flush()
        self.table_evidence = dict(item for table in self.tables for item in table.evidence())

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def flush(self):
        while self.characters and self.characters[-1] == " ":
            self.characters.pop()
            self.spans.pop()
            self.character_count -= 1
        if self.characters:
            block = TextBlock(
                f"b{len(self.blocks) + 1:06}",
                "".join(self.characters),
                self.spans,
                self.heading,
                self.supplemental,
            )
            self.blocks.append(block)
            if self.block_cell is not None:
                self.block_cell.blocks.append(block)
        self.characters, self.spans = [], []
        self.block_cell = None

    def table_context(self, tag, attributes, skip):
        if not self.include_table_evidence or tag not in {"table", "thead", "tr", "th", "td"}:
            return None
        table = row = cell = None
        header_group = False
        for parent, _, _, context in reversed(self.stack):
            if parent == "table":
                table = context
                break
            if parent == "tr":
                row = context
            if parent in {"td", "th"}:
                cell = context
            if parent == "thead":
                header_group = True
        if tag == "table":
            if table is not None:
                table.valid = False
            if skip:
                return None
            nested = any(parent == "table" for parent, *_ in self.stack)
            context = _Table(valid=not nested)
            self.tables.append(context)
            return context
        if table is None or not table.valid:
            return None
        if skip:
            table.valid = False
            return None
        if tag == "thead":
            return None
        if tag == "tr" and row is None:
            context = _TableRow(header_group)
            table.rows.append(context)
            return context
        if tag in {"td", "th"} and row is not None and cell is None:
            if all(
                (attributes.get(name, "1") or "").strip() == "1" for name in ("colspan", "rowspan")
            ):
                context = _TableCell(tag == "th" and attributes.get("scope") != "row")
                row.cells.append(context)
                return context
        table.valid = False
        return None

    def append(self, value, span):
        if not self.characters:
            self.heading = any(
                tag in {"h1", "h2", "h3", "h4", "h5", "h6"} for tag, *_ in self.stack
            )
            self.supplemental = bool(self.stack and self.stack[-1][2])
            if self.include_table_evidence:
                self.block_cell = next(
                    (
                        context
                        for tag, _, _, context in reversed(self.stack)
                        if tag in {"td", "th", "table"}
                    ),
                    None,
                )
                if not isinstance(self.block_cell, _TableCell):
                    self.block_cell = None
        for char in value:
            if char.isspace():
                if not self.characters or self.characters[-1] == " ":
                    continue
                char = " "
            self.characters.append(char)
            self.spans.append(span)
            self.character_count += 1
            if self.character_count > MAX_TEXT:
                raise ServiceError(413, "正文过长，当前最多支持 120000 字符，请拆分后上传。")

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in BLOCKS and not self.skipped:
            self.flush()
        data_type = (attributes.get("data-type") or "").strip().lower().replace("-", "_")
        existing = data_type == "citation"
        skip = (
            tag in {"head", "script", "style", "title", "template", "svg", "math"}
            or (existing and not self.include_citations)
            or "hidden" in attributes
            or attributes.get("aria-hidden") == "true"
            or bool(
                re.search(
                    r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                    attributes.get("style") or "",
                    re.I,
                )
            )
        )
        if existing:
            cid = attributes.get("data-citation-id")
            if not cid or cid not in self.existing_ids:
                self.existing += 1
            if cid:
                self.existing_ids.add(cid)
            if not self.skipped and not self.include_citations:
                self.flush()
        if tag not in VOID:
            supplemental = bool(self.stack and self.stack[-1][2]) or (
                tag in BLOCKS and data_type in _SUPPLEMENTAL_SECTIONS
            )
            context = self.table_context(tag, attributes, self.skipped or skip)
            self.stack.append((tag, skip, supplemental, context))
            if len(self.stack) > 512:
                raise ServiceError(413, "HTML 嵌套层级过深，请整理后上传。")
            self.skipped += skip
        if tag == "br" and not self.skipped:
            self.append(" ", None)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                popped = self.stack[i:]
                self.skipped -= sum(item[1] for item in popped)
                del self.stack[i:]
                if any(item[1] for item in popped):
                    self.flush()
                break
        if tag in BLOCKS and not self.skipped:
            self.flush()

    def handle_data(self, value):
        if not self.skipped:
            start = self.source_offset()
            for i, char in enumerate(value):
                self.append(char, (start + i, start + i + 1))

    def entity(self, prefix, name):
        if self.skipped:
            return
        start = self.source_offset()
        length = len(prefix) + len(name)
        if self.source[start + length : start + length + 1] == ";":
            length += 1
        raw = self.source[start : start + length]
        self.append(html.unescape(raw), (start, start + length))

    def handle_entityref(self, name):
        self.entity("&", name)

    def handle_charref(self, name):
        self.entity("&#", name)


def index_html(source, *, include_citations=False, include_table_evidence=False):
    index = TextIndex(
        source, include_citations=include_citations, include_table_evidence=include_table_evidence
    )
    length = sum(len(block.text) for block in index.blocks)
    if length > MAX_TEXT or len(index.blocks) > 6000:
        raise ServiceError(413, "正文过长，当前最多支持 120000 字符，请拆分文档后上传。")
    if not index.blocks and not index.existing:
        raise ServiceError(400, "HTML 中没有可识别的正文文本。")
    return index


def render(source, candidates, *, preview=False):
    blocks = {block.id: block for block in index_html(source).blocks}
    insertions = []
    for candidate in candidates:
        if not preview and candidate["status"] != "accepted":
            continue
        block = blocks.get(candidate["blockId"])
        if block is None or block.text[candidate["start"] : candidate["end"]] != candidate["quote"]:
            raise ServiceError(409, "原文与引用位置不一致，未写入标记。")
        metadata = html.escape(
            json.dumps(
                {"citationId": candidate["id"], "kind": candidate["kind"], "unverified": True},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            quote=True,
        )
        attrs = (
            f' data-citation-id="{candidate["id"]}" data-citation-status="{candidate["status"]}"'
        )
        if candidate["status"] == "accepted":
            attrs += f' data-type="citation" data-anno="{metadata}"'
        for start, end in block.parts(candidate["start"], candidate["end"]):
            insertions.append((start, end, "<span" + attrs + ">", "</span>"))
    insertions.sort(key=lambda item: item[0])
    cursor, output = 0, []
    for start, end, opening, closing in insertions:
        if start < cursor:
            raise ServiceError(409, "引用范围发生重叠，未写入标记。")
        output.extend([source[cursor:start], opening, source[start:end], closing])
        cursor = end
    output.append(source[cursor:])
    return "".join(output)


def preview_html(source, candidates):
    marked = render(source, candidates, preview=True)
    extra = (
        '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'
        + html.escape(CSP, quote=True)
        + """"><style>
html{scroll-behavior:smooth}
body{margin:28px;font:15px/1.8 system-ui,sans-serif;color:#26334d;overflow-wrap:anywhere}
img{max-width:100%}a{pointer-events:none}table{max-width:100%}
[data-citation-id]{cursor:pointer;border-radius:3px;pointer-events:auto}
[data-citation-status=pending]{background:#fff1b8;outline:1px dashed #d4a72c}
[data-citation-status=accepted],[data-type=citation]{background:#d9f7ed;outline:1px solid #55ad91}
[data-citation-status=rejected]{background:transparent;outline:none}
[data-citation-focus]{background:#dbeafe!important;outline:2px solid #5269c8!important}
</style>"""
    )
    return "<!doctype html>" + extra + re.sub(r"<!doctype[^>]*>", "", marked, flags=re.I)


def secure_html(source):
    prefix = (
        '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'
        + html.escape(CSP, quote=True)
        + '"><style>[data-type=citation]{background:#d9f7ed;'
        "outline:1px solid #55ad91;border-radius:2px}</style>"
    )
    return "<!doctype html>" + prefix + re.sub(r"<!doctype[^>]*>", "", source, flags=re.I)
