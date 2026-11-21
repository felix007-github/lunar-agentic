import json


def units(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def clip(text: str, limit: int) -> str:
    return text.encode("utf-16-le", errors="surrogatepass")[: limit * 2].decode(
        "utf-16-le", errors="ignore"
    )


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
