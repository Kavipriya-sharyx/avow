"""Uploads the calls listed in labels.csv, waits for the report and saves it.

    API_TOKEN=... python scripts/run_batch.py data/labels.csv --consents data/consents.json --delete

consents.json: { "staff_01": "<consent receipt>", ... }, one receipt per staff_id (see make_consent.py).
Every speaker needs valid consent, or nothing is processed.

file_path in labels.csv is relative to the folder of labels.csv. The files are uploaded under
their call_id, so original file names (which may hold names or numbers) are not sent.
"""

from __future__ import annotations

import argparse
import csv
import io
import time
from pathlib import Path

from client import DEFAULT_URL, check_url, multipart, request, request_json

SERVICE = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", type=Path)
    ap.add_argument("--consents", type=Path, help="default: consents.json next to labels.csv")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--out", type=Path, default=SERVICE / "data" / "reports")
    ap.add_argument("--delete", action="store_true", help="delete everything on the server after saving the report")
    args = ap.parse_args()
    url = check_url(args.url)

    with args.labels.open(newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    if not rows or not {"call_id", "file_path", "staff_id"} <= set(rows[0]):
        raise SystemExit("labels.csv needs the columns call_id, file_path, staff_id and at least one row")

    parts = []
    for row in rows:
        source = args.labels.parent / row["file_path"].strip()
        if not source.is_file():
            raise SystemExit(f"call {row['call_id']}: file not found: {source}")
        row["file_path"] = row["call_id"].strip() + source.suffix.lower()
        parts.append(("files", row["file_path"], source.read_bytes()))
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    consents = args.consents or args.labels.parent / "consents.json"
    if not consents.is_file():
        raise SystemExit(f"consent receipts not found: {consents} (one receipt per staff_id, see scripts/make_consent.py)")
    parts.insert(0, ("consents", "consents.json", consents.read_bytes()))
    parts.insert(0, ("labels", "labels.csv", text.getvalue().encode("utf-8")))

    body, content_type = multipart(parts)
    job = request_json("POST", f"{url}/api/v1/batch-report", body=body, content_type=content_type)
    base = f"{url}/api/v1/batch-report/{job['id']}"
    print(f"job {job['id']}: {job['calls']} calls")

    while True:
        status = request_json("GET", base)
        if status["status"] != "running":
            break
        print(f"  {status['processed']}/{status['calls']}")
        time.sleep(3)
    if status["status"] != "done":
        raise SystemExit(f"the job {status['status']}: see the service log")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_bytes(request("GET", base))
    (args.out / "report.md").write_bytes(request("GET", f"{base}?format=markdown"))
    if status["report"]["pairs"]:
        (args.out / "histogram.png").write_bytes(request("GET", f"{base}?format=histogram"))
    r = status["report"]
    print(f"used {r['calls_used']} calls, skipped {len(r['skipped'])}, EER {r['eer']}, suggested threshold {r['suggested_threshold']}")
    print(f"report saved in {args.out}")
    if args.delete:
        print(request_json("DELETE", f"{url}/api/v1/data"))


if __name__ == "__main__":
    main()
