"""Model JSON contracts and explicit data boundaries."""

import json
import re

from lunar_ai.common.search.errors import ServiceError


def model_input(instructions, value):
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": json.dumps(value, ensure_ascii=False)},
    ]


def parse_object(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ServiceError(502, "模型没有返回有效 JSON，请重试。") from error
    if not isinstance(value, dict):
        raise ServiceError(502, "模型结构化输出无效。")
    return value
