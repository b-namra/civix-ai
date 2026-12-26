"""Start the API on any operating system, with the road map loading in the background.

    python scripts/run_api.py                 # http://127.0.0.1:8000
    python scripts/run_api.py --port 55910    # another port
    python scripts/run_api.py --reload        # restart when the code changes (development)

Settings come from the environment or ``.env``, as for every other command. The road
network loads in the background after start-up (or from the prepared copy in
``ROUTING_NETWORK_CACHE_DIR``), so the API answers at once; ``/overview`` says
"roads loading" until the map is ready.
"""

from __future__ import annotations

import argparse

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    uvicorn.run("app.api.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
