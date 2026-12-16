"""Extract bounded, page-addressable text from managed contract PDFs."""

import hashlib
import re
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, apply_configuration
from pypdf.errors import PyPdfError

from lunar_api.common.citation_html import MAX_TEXT

_MAX_FILE_BYTES = 12 * 1024 * 1024
_MAX_STREAM_BYTES = 8 * 1024 * 1024
_MAX_PAGES = 200
_PARAGRAPH_BREAK = re.compile(r"\n[^\S\r\n]*\n+")
_ARTICLE_HEADING = re.compile(
    r"^[^\S\r\n]*第[一二三四五六七八九十百千零〇\d]+[条章节][、.：:]?"
    r"[^\S\r\n]*[^\s。！？；!?;][^\r\n。！？；!?;]{0,35}$",
    re.MULTILINE,
)
_HAN_WRAP = re.compile(r"(?<=[\u3400-\u9fff])[^\S\r\n]*\n[^\S\r\n]*(?=[\u3400-\u9fff])")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def pdf_file_version(file_id: str) -> str:
    """Bind evidence to immutable bytes without sharing the internal file ID."""
    digest = hashlib.sha256(f"dashboard-pdf-v1:{file_id}".encode()).hexdigest()
    return f"pdf:{digest}"


def read_pdf_blocks(path: Path, expected_digest: str) -> list[dict]:
    """Return complete extracted text or no blocks for unreadable or oversized PDFs."""
    try:
        with path.open("rb") as file:
            raw = file.read(_MAX_FILE_BYTES + 1)
        if (
            len(raw) > _MAX_FILE_BYTES
            or not raw.startswith(b"%PDF-")
            or hashlib.sha256(raw).hexdigest() != expected_digest
        ):
            return []
        with apply_configuration(
            maximum_declared_stream_length=_MAX_FILE_BYTES,
            array_based_stream_maximum_output_length=_MAX_STREAM_BYTES,
            lzw_maximum_output_length=_MAX_STREAM_BYTES,
            run_length_maximum_output_length=_MAX_STREAM_BYTES,
            zlib_maximum_output_length=_MAX_STREAM_BYTES,
            brotli_maximum_output_length=_MAX_STREAM_BYTES,
            stream_decoding_work_maximum_length=2 * _MAX_STREAM_BYTES,
            stream_parsing_work_maximum_count=200_000,
            page_tree_maximum_entries=3 * _MAX_PAGES,
            xform_maximum_invocations_per_extraction=500,
            jbig2dec_binary=None,
        ):
            reader = PdfReader(BytesIO(raw), root_object_recovery_limit=500)
            if reader.is_encrypted or len(reader.pages) > _MAX_PAGES:
                return []
            blocks = []
            total_text = 0
            section = ""
            for number, page in enumerate(reader.pages, 1):
                page_text = page.extract_text().replace("\r\n", "\n").replace("\r", "\n")
                total_text += len(page_text)
                if total_text > MAX_TEXT:
                    return []
                paragraphs = _PARAGRAPH_BREAK.split(
                    _ARTICLE_HEADING.sub(r"\n\n\g<0>\n\n", page_text)
                )
                for offset, paragraph in enumerate(paragraphs, 1):
                    cleaned = _CONTROL.sub("", _HAN_WRAP.sub("", paragraph))
                    if text := " ".join(cleaned.split()):
                        if _ARTICLE_HEADING.fullmatch(text):
                            section = text
                        blocks.append(
                            {
                                "id": f"p{number:06}-{offset}",
                                "text": text,
                                "section": section,
                                "page": number,
                            }
                        )
            return blocks
    except (
        OSError,
        PyPdfError,
        EOFError,
        AssertionError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
        NotImplementedError,
    ):
        return []
