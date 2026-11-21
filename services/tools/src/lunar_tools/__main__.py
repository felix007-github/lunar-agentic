"""Serve the legal document tools over stdio or loopback Streamable HTTP."""

import argparse
from collections.abc import Sequence

from lunar_tools.server import DEFAULT_PORT, _http_options, create_server


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "port must be an integer from 1 to 65535"
        ) from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")
    return port


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="streamable-http",
        help="MCP transport (default: streamable-http)",
    )
    parser.add_argument(
        "--port",
        type=_port,
        help=f"loopback HTTP port (default: {DEFAULT_PORT}; requires streamable-http)",
    )
    arguments = parser.parse_args(argv)
    if arguments.transport == "stdio":
        if arguments.port is not None:
            parser.error("--port requires --transport streamable-http")
        create_server().run(transport="stdio")
        return

    port = arguments.port if arguments.port is not None else DEFAULT_PORT
    create_server().run(transport="streamable-http", port=port, **_http_options(port))


if __name__ == "__main__":
    main()
