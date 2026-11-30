from html.parser import HTMLParser

import pytest

from lunar_api.citations.html import index_html, preview_html, render, sanitize
from lunar_api.citations.service import validate_candidates
from lunar_api.search.core.protocol import ServiceError


class Text(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.parts = []
        self.feed(source)

    def handle_data(self, data):
        self.parts.append(data)


def candidate(source, quote):
    block = index_html(source).blocks[0]
    start = block.text.index(quote)
    return {
        "id": "a" * 32,
        "blockId": block.id,
        "start": start,
        "end": start + len(quote),
        "quote": quote,
        "kind": "case",
        "status": "accepted",
    }


@pytest.mark.parametrize(
    "content,quote",
    [
        (
            "See <em>Example v. Sample</em>, 123 Test 456 (2026).",
            "Example v. Sample, 123 Test 456 (2026)",
        ),
        ("😀 See A&amp;B v. Sample, 123 Test 456 (2026).", "A&B v. Sample, 123 Test 456 (2026)"),
        ("中文引用：<strong>《示例法》</strong> 第十二条。", "《示例法》 第十二条"),
        ("Alpha \n <em>v.</em>   Beta, 123 Test 4.", "Alpha v. Beta, 123 Test 4"),
        ("Example<br>v. Sample, 123 Test 4.", "Example v. Sample, 123 Test 4"),
    ],
)
def test_annotation_preserves_text_entities_and_inline_formatting(content, quote):
    source = sanitize(("<p>" + content + "</p>").encode())
    result = render(source, [candidate(source, quote)])
    assert "".join(Text(result).parts) == "".join(Text(source).parts)
    assert result.count("<em>") == source.count("<em>")
    assert result.count("<strong>") == source.count("<strong>")
    assert 'data-type="citation"' in result
    assert "&quot;unverified&quot;:true" in result


def test_existing_citations_are_preserved_and_excluded_from_ai_input():
    source = sanitize(
        b'<p>See <span data-type="citation" data-anno="{&quot;lni&quot;:&quot;existing&quot;}">'
        b"Existing Act</span> and New Act.</p>"
    )
    index = index_html(source)
    assert index.existing == 1
    assert all("Existing Act" not in block.text for block in index.blocks)
    assert render(source, []) == source


def test_form_wrappers_comments_and_static_math_do_not_erase_document_content():
    source = sanitize(
        b'<form action="/post"><!-- saved metadata --><p data-type style>Actual Act</p>'
        b'<math><mi>x</mi></math><input name="secret" value="hidden"></form>'
    )
    assert "<form" not in source and "<input" not in source
    assert "<!-- saved metadata -->" in source and "<math>" in source
    assert [block.text for block in index_html(source).blocks] == ["Actual Act"]


def test_segmented_marks_remain_one_logical_existing_citation_on_reimport():
    source = "<p><em>Example</em> v. Sample</p>"
    exported = render(source, [candidate(source, "Example v. Sample")])
    assert exported.count('data-type="citation"') == 2
    assert index_html(exported).existing == 1


def test_active_html_is_removed_and_preview_policy_precedes_all_content():
    source = sanitize(
        b'<img src="https://external.invalid/a.png" onerror="alert(1)">'
        b"<head><style>p{color:navy}</style><script>alert(1)</script></head>"
        b'<p onclick="bad()">Text<a href="jav&#97;script:bad()">link</a>'
        b'<iframe src="https://external.invalid"></iframe></p>'
    )
    assert "onerror" not in source and "onclick" not in source
    assert "<script" not in source and "<iframe" not in source
    assert "javascript:" not in source and "<style>p{color:navy}</style>" in source
    preview = preview_html(source, [])
    assert preview.index("Content-Security-Policy") < preview.index("<img")
    assert "script-src &#x27;none&#x27;" in preview


def test_spans_cannot_drift_or_overlap():
    source = "<p>Example v. Sample</p>"
    item = candidate(source, "Example v. Sample")
    with pytest.raises(ServiceError, match="重叠"):
        render(source, [item, item])
    with pytest.raises(ServiceError, match="不一致"):
        render("<p>Changed source</p>", [item])


def test_model_text_must_exist_in_the_supplied_window():
    block = index_html("<p>Actual Act</p>").blocks[0]
    with pytest.raises(ServiceError, match="逐字对应"):
        validate_candidates(
            '{"citations":[{"blockId":"window","quote":"Invented Act",'
            '"kind":"statute","occurrence":0}]}',
            {"window": (block, 0, block.text)},
            {"window"},
        )


@pytest.mark.parametrize(
    "source", [b"<script>unclosed", b"not html", b"\xff\xfe<p>bad encoding</p>", b"<p></p>"]
)
def test_invalid_or_empty_documents_are_rejected(source):
    with pytest.raises(ServiceError):
        index_html(sanitize(source))


@pytest.mark.parametrize(
    "source",
    [
        "<p>" + "x" * 120_001 + "</p>",
        "<div>" * 513 + "Actual Act" + "</div>" * 513,
    ],
)
def test_text_and_nesting_limits_are_enforced_during_parsing(source):
    with pytest.raises(ServiceError) as error:
        index_html(source)
    assert error.value.status == 413
