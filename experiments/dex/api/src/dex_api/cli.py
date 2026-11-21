"""Console entry points for the local API service."""

import uvicorn


def dev() -> None:
    """Run the development server with automatic reload."""
    uvicorn.run("dex_api.app:app", host="127.0.0.1", port=8002, reload=True)


def start() -> None:
    """Run the server without the development file watcher."""
    uvicorn.run("dex_api.app:app", host="127.0.0.1", port=8002)


if __name__ == "__main__":
    dev()
