"""Project verifiable table evidence without changing original citation anchors."""

import pytest
from lunar_ai.common.search.citations import EVIDENCE_CHUNK_TEXT_LIMIT, TABLE_ROW_BLOCK_PREFIX
from lunar_ai.services.search.library_retrieval import LibraryDocument

from lunar_api.common.citation_html import index_html
from lunar_api.services.library.preindex import retrieval_document


def test_table_evidence_preserves_original_blocks_and_projects_each_row_with_its_headers():
    html = (
        "<h2>付款节点</h2><table><thead><tr><th>付款节点</th><th>比例</th>"
        "<th>金额</th><th>证明材料</th></tr></thead><tbody>"
        "<tr><td>启动</td><td>30%</td><td>二十四万元</td><td>启动记录</td></tr>"
        "<tr><td>项目验收</td><td>30%</td><td>二十四万元</td>"
        "<td><p>双方验收确认单</p><p>盖章版本</p></td></tr>"
        "<tr><td>缺件复核</td><td></td><td>十万元</td><td>复核记录</td></tr>"
        "</tbody></table><p>相关资料提交后付款。</p>"
    )
    normal = index_html(html, include_citations=True)
    indexed = index_html(html, include_citations=True, include_table_evidence=True)
    assert indexed.blocks == normal.blocks
    assert not normal.table_evidence
    by_id = {block.id: block.text for block in indexed.blocks}
    rows = {by_id[anchor]: evidence for anchor, evidence in indexed.table_evidence.items()}
    assert set(rows) == {"启动", "项目验收", "缺件复核"}
    assert rows["项目验收"]["text"] == (
        "付款节点：项目验收；比例：30%；金额：二十四万元；证明材料：双方验收确认单 盖章版本"
    )
    assert [by_id[id_] for id_ in rows["项目验收"]["cellBlockIds"]] == [
        "项目验收",
        "30%",
        "二十四万元",
        "双方验收确认单",
        "盖章版本",
    ]
    assert rows["缺件复核"]["text"] == "付款节点：缺件复核；金额：十万元；证明材料：复核记录"
    originals = [
        {"id": block.id, "text": block.text, "section": "付款节点"}
        | (
            {"tableEvidence": indexed.table_evidence[block.id]}
            if block.id in indexed.table_evidence
            else {}
        )
        for block in indexed.blocks
    ]
    source = {
        "itemId": "fixture",
        "title": "付款协议",
        "revision": "current",
        "documentType": "contract",
        "blocks": originals,
    }
    projected = retrieval_document(source)
    LibraryDocument.model_validate(projected)
    assert (
        len(
            [
                block
                for block in projected["blocks"]
                if block["id"].startswith(TABLE_ROW_BLOCK_PREFIX)
            ]
        )
        == 3
    )
    assert {block["text"] for block in projected["blocks"]}.isdisjoint(
        {"启动记录", "双方验收确认单", "盖章版本", "二十四万元"}
    )
    assert projected["blocks"][-1]["text"] == "相关资料提交后付款。"
    assert len(source["blocks"]) == len(normal.blocks)


@pytest.mark.parametrize(
    "rows",
    [
        "<tr><th>名称</th><th>金额</th></tr><tr><td colspan='2'>合并单元格</td></tr>",
        "<tr><th>名称</th><th>金额</th></tr><tr><td rowspan>无效跨行</td><td>一百元</td></tr>",
        "<tr><th>名称</th><th>金额</th></tr><tr><td hidden>隐藏</td><td>一百元</td></tr>",
        "<tr><th>名称</th><th>金额</th></tr><tr><td>缺少一列</td></tr>",
        "<tr><td>没有表头</td><td>一百元</td></tr><tr><td>名称</td><td>二百元</td></tr>",
        "<tr><th>名称</th><th>金额</th></tr><tr><td>长行</td><td>"
        + "文" * EVIDENCE_CHUNK_TEXT_LIMIT
        + "</td></tr>",
        "<tr><th>名称</th><th>金额</th></tr><tr><td>嵌套<table><tr><td>项</td></tr>"
        "</table></td><td>一百元</td></tr>",
    ],
)
def test_ambiguous_or_oversized_tables_keep_only_the_existing_physical_blocks(rows):
    html = f"<table>{rows}</table>"
    indexed = index_html(html, include_table_evidence=True)
    assert not indexed.table_evidence
    assert indexed.blocks == index_html(html).blocks


def test_projection_does_not_group_runs_outside_the_requested_body():
    document = {
        "blocks": [
            {
                "id": "b1",
                "text": "项目验收",
                "tableEvidence": {
                    "text": "阶段：项目验收；金额：二十四万元",
                    "cellBlockIds": ["b1", "b2"],
                },
            },
            {"id": "b2", "text": "二十四万元", "supplemental": True},
        ]
    }
    assert retrieval_document(document, body_only=True)["blocks"] == [
        {"id": "b1", "text": "项目验收"},
    ]
