"""Download Nasdaq's available historical window for exchange directory candidates."""

import gzip
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import quote

from equity_history import ROOT, additional_candidate, classification, directory


def main():
    cutoff = sorted((ROOT / "raw").glob("yahoo-????-??-??"))[-1].name[6:]
    dest = ROOT / "raw" / ("nasdaq-" + cutoff)
    dest.mkdir(exist_ok=True)
    halt = Event()

    def fetch(symbol):
        path = dest / (symbol + ".json.gz")
        if halt.is_set() or path.exists():
            return
        provider_symbol = symbol.replace(".", "/")
        url = f"https://api.nasdaq.com/api/quote/{quote(symbol, safe='')}/historical?assetclass=stocks&fromdate=1960-01-01&todate={cutoff}&limit=20000"
        r = subprocess.run(
            ["curl", "-sSL", "--max-time", "25", "-A", "Mozilla/5.0", "-w", "\n%{http_code}", url],
            capture_output=True,
        )
        blob, _, status = r.stdout.rpartition(b"\n")
        try:
            if status in (b"403", b"429"):
                halt.set()
            if status != b"200":
                raise ValueError(status.decode() or "network failure")
            data = json.loads(blob)["data"]
            rows = data["tradesTable"]["rows"]
            if (
                not rows
                or len(rows) != int(data["totalRecords"])
                or data["symbol"].upper() not in (symbol, provider_symbol)
            ):
                raise ValueError("unusable series")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(gzip.compress(blob, compresslevel=2))
            tmp.replace(path)
        except (ValueError, TypeError, KeyError) as exc:
            return symbol, str(exc)
        finally:
            time.sleep(0.3)

    symbols = [
        r["Symbol"]
        for r in directory()
        if classification(r) == "ordinary_candidate" or additional_candidate(r)
    ]
    with ThreadPoolExecutor(4) as pool, (dest / "attempts.jsonl").open("a") as out:
        for item in pool.map(fetch, symbols):
            if item:
                print(json.dumps(item), file=out, flush=True)
    print("downloaded", len(list(dest.glob("*.gz"))), "blocked", halt.is_set())


if __name__ == "__main__":
    main()
