"""PageIndex v0.8.11's deterministic Markdown tree builder.

Copyright (c) 2025 Vectify AI. See pageindex_LICENSE.txt for the MIT license.
Source: https://github.com/VectifyAI/PageIndex/blob/34d3be8bddf3e2a80312b85c901f72572fa5eb9e/pageindex/page_index_md.py
Copied in isolation with formatting changes only.
"""


def build_tree_from_nodes(node_list):
    if not node_list:
        return []

    stack = []
    root_nodes = []
    node_counter = 1

    for node in node_list:
        current_level = node["level"]

        tree_node = {
            "title": node["title"],
            "node_id": str(node_counter).zfill(4),
            "text": node["text"],
            "line_num": node["line_num"],
            "nodes": [],
        }
        node_counter += 1

        while stack and stack[-1][1] >= current_level:
            stack.pop()
        if not stack:
            root_nodes.append(tree_node)
        else:
            parent_node, parent_level = stack[-1]  # noqa: RUF059
            parent_node["nodes"].append(tree_node)

        stack.append((tree_node, current_level))

    return root_nodes
