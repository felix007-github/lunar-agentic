"""Explicit sample corpus and stdio fixture; never part of the runtime package."""


def sample_documents():
    rows = []
    for topic, word in (("delivery", "交付"), ("payment", "付款")):
        for index, state, year in (
            (1, "加州", 2021),
            (2, "加州", 2022),
            (3, "纽约州", 2025),
            (4, "纽约州", 2023),
            (5, "新泽西州", 2024),
        ):
            # Equal keyword frequency lets tests verify filtering before limits.
            rows.append(
                {
                    "id": f"DEMO-{topic.upper()}-{index}",
                    "title": f"合成合同{word}资料 {index}",
                    "jurisdiction": state,
                    "year": year,
                    "topic": f"合同 {word}",
                    "text": f"合同{word}争议资料。该合成记录讨论{word}约定、沟通记录及证据核对。内容仅为工具执行演示，不对应真实案件或法律结论。",
                    "synthetic": True,
                }
            )
    return rows


if __name__ == "__main__":
    import argparse

    from lunar_tools.capabilities.legal import DocumentCatalog
    from lunar_tools.server import _http_options, create_server

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    arguments = parser.parse_args()
    server = create_server(DocumentCatalog(sample_documents()))
    if arguments.port is None:
        server.run(transport="stdio")
    else:
        server.run(
            transport="streamable-http",
            port=arguments.port,
            **_http_options(arguments.port),
        )
