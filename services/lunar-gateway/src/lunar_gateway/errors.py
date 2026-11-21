from typing import Literal


class GatewayError(Exception):
    """Safe transport failure with no request URL, authorization or upstream body."""

    def __init__(
        self,
        category: Literal["unconfigured", "http", "transport", "response"],
        kind: str,
        reason: str,
        http_status: int | None = None,
    ):
        super().__init__(reason)
        self.category, self.kind = category, kind
        self.reason, self.http_status = reason, http_status
