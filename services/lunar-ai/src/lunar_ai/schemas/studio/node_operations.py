"""Semantic bounds for generic node edits; wire shape lives in the public contract."""

from lunar_ai.common.studio.text import units

CHILD_TAGS = {
    "blockquote": {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "blockquote"},
    "ul": {"li"},
    "ol": {"li"},
    "li": {"p", "ul", "ol", "blockquote"},
    "table": {"thead", "tbody", "tfoot", "tr"},
    "thead": {"tr"},
    "tbody": {"tr"},
    "tfoot": {"tr"},
    "tr": {"td", "th"},
    "td": {"p", "ul", "ol", "blockquote"},
    "th": {"p", "ul", "ol", "blockquote"},
}
ROOT_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "ul", "ol", "table"}


def validate_content(content):
    count = characters = 0

    def visit(node, depth):
        nonlocal count, characters
        count += 1
        if count > 256 or depth > 6:
            raise ValueError("Content structure exceeds its limits")
        allowed = CHILD_TAGS.get(node["tagName"])
        if allowed is not None:
            if "text" in node or not node.get("children"):
                raise ValueError("Container requires child nodes")
            for child in node["children"]:
                if child["tagName"] not in allowed:
                    raise ValueError("Invalid content parent/child relationship")
                visit(child, depth + 1)
            if node["tagName"] == "table":
                rows = [
                    row
                    for child in node["children"]
                    for row in ([child] if child["tagName"] == "tr" else child["children"])
                ]
                if len({len(row["children"]) for row in rows}) != 1:
                    raise ValueError("Generated tables require a rectangular cell grid")
        else:
            if "children" in node or "text" not in node or "\0" in node["text"]:
                raise ValueError("Text block requires plain text")
            characters += units(node["text"])
            if characters > 20000:
                raise ValueError("Content text exceeds its budget")

    for node in content:
        if node["tagName"] not in ROOT_TAGS:
            raise ValueError("Invalid content root")
        visit(node, 1)
