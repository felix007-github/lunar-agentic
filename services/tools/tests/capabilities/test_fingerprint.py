import copy
import shutil
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from lunar_tools.capabilities.legal import (
    CatalogError,
    CatalogValidationError,
    DocumentNotFoundError,
    catalog,
    implementation_fingerprint,
)
from lunar_tools.capabilities.legal import fingerprint as fingerprint_module

try:
    from ..fixtures import sample_documents
except ImportError:
    from fixtures import sample_documents


class FingerprintTests(unittest.TestCase):
    def test_engine_identity_is_part_of_recovery_fingerprint(self):
        before = implementation_fingerprint()
        with patch.object(
            catalog, "SEARCH_ENGINE", {**catalog.SEARCH_ENGINE, "version": 2}
        ):
            self.assertNotEqual(before, implementation_fingerprint())

    def test_stable_fingerprint_tracks_data_content_and_corpus_order(self):
        documents = sample_documents()
        original = implementation_fingerprint(documents)
        self.assertEqual(original, implementation_fingerprint(documents))
        self.assertEqual(len(original), 64)
        self.assertNotEqual(
            original, implementation_fingerprint(list(reversed(documents)))
        )
        changed = copy.deepcopy(documents)
        changed[0]["text"] += " Changed evidence."
        self.assertNotEqual(original, implementation_fingerprint(changed))
        # JSON key insertion order is not a semantic document change.
        reordered_keys = [
            dict(reversed(list(document.items()))) for document in documents
        ]
        self.assertEqual(original, implementation_fingerprint(reordered_keys))

    def test_default_fingerprint_matches_an_explicit_empty_catalog(self):
        self.assertEqual(implementation_fingerprint(), implementation_fingerprint([]))
        self.assertEqual(
            implementation_fingerprint(),
            implementation_fingerprint(catalog.DocumentCatalog().rows),
        )

    def test_fingerprint_is_portable_across_install_locations_and_newlines_but_tracks_code(
        self,
    ):
        root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        directory = root / str(uuid4())
        directory.mkdir(parents=True)
        try:
            outputs = []
            for label, newline in (("first", "\n"), ("relocated", "\r\n")):
                destination = directory / label / "lunar_tools"
                for source in Path(str(files("lunar_tools"))).rglob("*.py"):
                    relative = source.relative_to(Path(str(files("lunar_tools"))))
                    target = destination / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if source.name.endswith(".py"):
                        content = (
                            source.read_text(encoding="utf-8")
                            .replace("\r\n", "\n")
                            .replace("\r", "\n")
                        )
                        target.write_bytes(
                            content.replace("\n", newline).encode("utf-8")
                        )

                def relocated(name, destination=destination):
                    return (
                        destination
                        if name == "lunar_tools"
                        else destination / "capabilities" / "legal"
                    )

                with patch.object(fingerprint_module, "files", side_effect=relocated):
                    outputs.append(implementation_fingerprint())
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], implementation_fingerprint())
            changed_source = (
                directory
                / "relocated"
                / "lunar_tools"
                / "capabilities"
                / "legal"
                / "catalog.py"
            )
            with changed_source.open("ab") as output:
                output.write(b"\r\n# Changed implementation identity.\r\n")
            with patch.object(fingerprint_module, "files", side_effect=relocated):
                self.assertNotEqual(implementation_fingerprint(), outputs[0])
        finally:
            self.assertEqual(directory.resolve().parent, root.resolve())
            shutil.rmtree(directory)

    def test_errors_have_domain_messages_without_http_or_mcp_attributes(self):
        for error_type in (CatalogValidationError, DocumentNotFoundError):
            with self.subTest(error_type=error_type):
                error = error_type("安全的领域错误说明。")
                self.assertIsInstance(error, CatalogError)
                self.assertEqual(str(error), "安全的领域错误说明。")
                self.assertFalse(hasattr(error, "status"))
                self.assertFalse(hasattr(error, "message"))
