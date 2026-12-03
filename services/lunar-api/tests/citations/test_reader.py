"""The public text reader preserves evidence and enforces conversation ownership."""

from dataclasses import FrozenInstanceError
from unittest.mock import patch

import pytest

from lunar_api.app import create_app
from lunar_api.citations import html
from lunar_api.citations.reader import CitationDocumentReader
from lunar_api.citations.repository import CitationRepository
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_reader_preserves_visible_citations_and_rejects_other_conversations(tmp_path):
    repository = CitationRepository(tmp_path / "citations.sqlite3")
    source = (
        '<h1>Minutes</h1><p>76 records under <span data-type="citation">Archive Act</span>.</p>'
    )
    saved = repository.create("minutes.html", source, 38, 1, "owner")
    reader = CitationDocumentReader(repository)
    content = await reader.read("owner", saved["id"])
    assert content.id == saved["id"]
    assert content.filename == "minutes.html"
    assert content.revision == saved["revision"]
    assert [(block.text, block.heading) for block in content.blocks] == [
        ("Minutes", True),
        ("76 records under Archive Act.", False),
    ]
    assert len({block.id for block in content.blocks}) == 2
    with pytest.raises(FrozenInstanceError):
        content.blocks[0].text = "Changed"
    with pytest.raises(ServiceError) as forbidden:
        await reader.read("another-chat", saved["id"])
    assert forbidden.value.status == 404
    assert repository.get(saved["id"]) == saved


def test_changed_html_reader_invalidates_the_search_execution_identity(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", env_file=None, environ={}, legacy=False)
    before = create_app(settings).state.search.local_runtime
    assert create_app(settings).state.search.local_runtime == before
    changed_source = tmp_path / "parser.py"
    changed_source.write_text("# revised HTML extraction\n", encoding="utf-8")
    with patch.object(html, "__file__", str(changed_source)):
        changed = create_app(settings).state.search.local_runtime
    assert changed != before
