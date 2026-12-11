"""Render a structured Assistant answer as Markdown."""


def summary_markdown(value):
    points = "\n".join(
        f"- {point['text']} " + " ".join(f"[{identifier}]" for identifier in point["citationIds"])
        for point in value["points"]
    )
    return f"{value['conclusion']}\n\n{points}\n\n**资料限制：**{value['limitations']}"
