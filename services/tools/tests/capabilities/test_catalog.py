import unittest

from lunar_tools.capabilities import legal
from lunar_tools.capabilities.legal import (
    CatalogValidationError,
    DocumentCatalog,
    DocumentNotFoundError,
)

try:
    from ..fixtures import sample_documents
except ImportError:
    from fixtures import sample_documents


class CatalogTests(unittest.TestCase):
    def test_default_catalog_is_empty_and_has_no_embedded_sample_factory(self):
        catalog = DocumentCatalog()
        self.assertEqual(catalog.rows, [])
        self.assertEqual(catalog.search("合同", limit=10), [])
        self.assertEqual(catalog.open([]), [])
        with self.assertRaises(DocumentNotFoundError):
            catalog.get("DEMO-DELIVERY-1")
        self.assertFalse(hasattr(legal, "documents"))
        self.assertFalse(hasattr(legal.catalog, "documents"))
        catalog.rows.append(sample_documents()[0])
        self.assertEqual(DocumentCatalog().rows, [])

    def test_search_preserves_baseline_order_and_filters_before_limit(self):
        catalog = DocumentCatalog(sample_documents())
        baseline = catalog.search("合同 交付")
        self.assertEqual(
            [row["id"] for row in baseline], ["DEMO-DELIVERY-1", "DEMO-DELIVERY-2"]
        )
        self.assertTrue(all(row["jurisdiction"] == "加州" for row in baseline))
        scoped = catalog.search(
            "合同 交付", jurisdiction="纽约州", year_from=2024, limit=1
        )
        self.assertEqual([row["id"] for row in scoped], ["DEMO-DELIVERY-3"])
        self.assertIn("text", scoped[0])
        self.assertTrue(scoped[0]["synthetic"])
        self.assertEqual(
            catalog.search("合同 付款", jurisdiction="马萨诸塞州", year_from=2025), []
        )
        self.assertEqual(len(catalog.search("合同", limit=10)), 10)

    def test_operator_names_and_sql_fragments_are_literal_keywords(self):
        rows = sample_documents()[:2]
        rows[0]["topic"] = "合同 OR 交付"
        rows[1]["topic"] = "合同 付款"
        catalog = DocumentCatalog(rows)
        self.assertEqual(
            [row["id"] for row in catalog.search("合同 OR")], [rows[0]["id"]]
        )
        self.assertEqual(catalog.search("合同 OR 付款"), [])
        for query in (
            '" OR 1=1 --',
            "合*",
            "content:合同",
            '"',
            "*",
            "NEAR(合同 付款)",
        ):
            with self.subTest(query=query):
                self.assertEqual(catalog.search(query), [])
        self.assertEqual(catalog.get(rows[1]["id"])["topic"], "合同 付款")

    def test_unicode_words_are_case_and_accent_insensitive_without_substring_matches(
        self,
    ):
        rows = sample_documents()[:2]
        rows[0]["topic"] = "Café CONTRACT"
        rows[1]["topic"] = "Cafeteria contracts"
        catalog = DocumentCatalog(rows)
        for query in ("cafe contract", "CAFÉ", "cafe-contract"):
            with self.subTest(query=query):
                self.assertEqual(
                    [row["id"] for row in catalog.search(query)], [rows[0]["id"]]
                )
        for query in ("caf", "contr", "contract-cafe", "---"):
            with self.subTest(query=query):
                self.assertEqual(catalog.search(query), [])

    def test_chinese_words_and_punctuated_phrases_preserve_token_boundaries(self):
        rows = sample_documents()[:2]
        rows[0]["topic"] = "合同 交付"
        rows[1]["topic"] = "合同交付"
        catalog = DocumentCatalog(rows)
        self.assertEqual([row["id"] for row in catalog.search("合同")], [rows[0]["id"]])
        self.assertEqual(
            [row["id"] for row in catalog.search("合同-交付")], [rows[0]["id"]]
        )
        self.assertEqual(
            [row["id"] for row in catalog.search("合同交付")], [rows[1]["id"]]
        )
        self.assertEqual(catalog.search("交付-合同"), [])

    def test_bm25_uses_frequency_and_length_then_stable_corpus_order(self):
        rows = sample_documents()[:3]
        rows[0]["topic"] = "contract payment"
        rows[1]["topic"] = "contract contract payment"
        rows[2]["topic"] = "contract warranty warranty warranty payment"
        catalog = DocumentCatalog(rows)
        self.assertEqual(
            [row["id"] for row in catalog.search("contract", limit=3)],
            [rows[1]["id"], rows[0]["id"], rows[2]["id"]],
        )
        rows[1]["topic"] = rows[0]["topic"]
        self.assertEqual(
            [row["id"] for row in catalog.search("contract", limit=3)],
            [rows[0]["id"], rows[1]["id"], rows[2]["id"]],
        )

    def test_reads_are_independent_copies_and_open_preserves_order_and_duplicates(self):
        rows = sample_documents()
        rows[0]["details"] = {"tags": ["original"]}
        catalog = DocumentCatalog(rows)
        searched = catalog.search("合同 交付")
        searched[0]["text"] = "changed search result"
        searched[0]["details"]["tags"].append("changed")
        self.assertEqual(rows[0]["details"]["tags"], ["original"])
        first = catalog.get(rows[0]["id"])
        first["details"]["tags"].append("another change")
        self.assertEqual(catalog.get(rows[0]["id"]), rows[0])
        opened = catalog.open([rows[1]["id"], rows[0]["id"], rows[1]["id"]])
        self.assertEqual(
            [row["id"] for row in opened], [rows[1]["id"], rows[0]["id"], rows[1]["id"]]
        )
        opened[0]["text"] = "changed first occurrence"
        self.assertEqual(opened[2]["text"], rows[1]["text"])
        self.assertEqual(catalog.open([]), [])

    def test_unknown_ids_are_exact_catalog_lookups(self):
        catalog = DocumentCatalog(sample_documents())
        for identifier in (
            "missing",
            "../README.md",
            "https://example.test/document",
            " DEMO-DELIVERY-1 ",
        ):
            with (
                self.subTest(identifier=identifier),
                self.assertRaises(DocumentNotFoundError),
            ):
                catalog.get(identifier)
        with self.assertRaises(DocumentNotFoundError):
            catalog.open(["DEMO-DELIVERY-1", "missing"])

    def test_invalid_search_inputs_are_domain_validation_errors(self):
        catalog = DocumentCatalog(sample_documents())
        invalid = [
            {"query": value}
            for value in (None, True, 1, "", "  \t\n", "x" * 501, "合同\x00交付")
        ]
        invalid += [
            {"query": "合同", "jurisdiction": value}
            for value in ("", "   ", "x" * 81, True, 1)
        ]
        invalid += [
            {"query": "合同", "year_from": value}
            for value in (True, False, -1, 2101, 2024.0, "2024", None)
        ]
        invalid += [
            {"query": "合同", "limit": value}
            for value in (True, False, -1, 0, 11, 2.0, "2", None)
        ]
        for arguments in invalid:
            with (
                self.subTest(arguments=arguments),
                self.assertRaises(CatalogValidationError),
            ):
                catalog.search(**arguments)

    def test_search_accepts_documented_boundaries(self):
        catalog = DocumentCatalog(sample_documents())
        self.assertEqual(catalog.search("x" * 500), [])
        self.assertEqual(len(catalog.search("合同", year_from=0, limit=1)), 1)
        self.assertEqual(catalog.search("合同", year_from=2100, limit=10), [])
        self.assertEqual(catalog.search("合同", jurisdiction="x" * 80), [])
        self.assertEqual(catalog.search(" 合同\t交付\n"), catalog.search("合同 交付"))
        self.assertEqual(DocumentCatalog([]).search("合同"), [])

    def test_invalid_read_inputs_are_domain_validation_errors(self):
        catalog = DocumentCatalog(sample_documents())
        for identifier in (None, True, 1, "", " \t"):
            with (
                self.subTest(identifier=identifier),
                self.assertRaises(CatalogValidationError),
            ):
                catalog.get(identifier)
        for identifiers in ("DEMO-DELIVERY-1", None, {"id": "DEMO-DELIVERY-1"}, [True]):
            with (
                self.subTest(identifiers=identifiers),
                self.assertRaises(CatalogValidationError),
            ):
                catalog.open(identifiers)
