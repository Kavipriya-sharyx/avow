"""Deletes the test data after the test.

    API_TOKEN=... python scripts/purge.py            # server: jobs, reports, temp files
    python scripts/purge.py --local --no-server      # this machine: services/speaker-verification/data/

--local removes the whole data/ folder, including any recordings and reports you put there.
It does not touch copies you made elsewhere.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from client import DEFAULT_URL, check_url, request_json

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--local", action="store_true", help="also remove the local data/ folder")
    ap.add_argument("--no-server", action="store_true", help="do not call the service")
    args = ap.parse_args()
    if not args.no_server:
        print(request_json("DELETE", f"{check_url(args.url)}/api/v1/data"))
    if args.local:
        shutil.rmtree(DATA, ignore_errors=True)
        print(f"removed {DATA}" if not DATA.exists() else f"could not remove all of {DATA}")


if __name__ == "__main__":
    main()
