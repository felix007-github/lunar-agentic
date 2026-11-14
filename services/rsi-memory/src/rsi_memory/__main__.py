"""Console entry point: uv run rsi-memory."""
import argparse
import os
from rsi_memory.core.paths import PACKAGE_ROOT, SERVICE_ROOT

import uvicorn
from dotenv import load_dotenv


def main():
    root = SERVICE_ROOT
    load_dotenv(root / ".env")
    parser = argparse.ArgumentParser(description="Start the RSI Memory backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.getenv("BACKEND_PORT", "4319")))
    parser.add_argument("--reload", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    uvicorn.run("rsi_memory.api.application:create_app", factory=True, host=args.host, port=args.port,
                reload=args.reload, reload_dirs=[str(PACKAGE_ROOT)] if args.reload else None)


if __name__ == "__main__":
    main()
