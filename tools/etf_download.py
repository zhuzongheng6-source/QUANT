"""Download one historical daily response per non-test ETF in the local Nasdaq directory."""

import gzip
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, time as midnight
from pathlib import Path
from threading import Event
from urllib.parse import quote

from equity_history import NY, ROOT, directory


def fetch_all():
    end = datetime.now(NY).date() - timedelta(days=1)
    folder = ROOT / "raw" / f"etf-yahoo-{end}"
    folder.mkdir(exist_ok=True)
    stop = int(datetime.combine(end + timedelta(days=1), midnight(), NY).timestamp())
    limited = Event()

    def fetch(row):
        symbol = row["Symbol"]
        file = folder / (symbol + ".json.gz")
        if file.exists() or limited.is_set():
            return
        ticker = symbol.replace(".", "-")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker, safe='')}?period1=0&period2={stop}&interval=1d&events=div%2Csplits%2CcapitalGains"
        r = subprocess.run(
            ["curl", "-sSL", "--max-time", "30", "-A", "Mozilla/5.0", "-w", "\n%{http_code}", url],
            capture_output=True,
        )
        body, _, code = r.stdout.rpartition(b"\n")
        if code in (b"429", b"403"):
            limited.set()
        try:
            if code != b"200":
                raise ValueError("HTTP " + code.decode())
            y = json.loads(body)["chart"]["result"][0]
            if y["meta"]["symbol"].upper() != ticker or not y.get("timestamp"):
                raise ValueError("empty or symbol mismatch")
            tmp = file.with_suffix(".part")
            tmp.write_bytes(gzip.compress(body, compresslevel=2))
            tmp.replace(file)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            return symbol, str(exc)
        finally:
            time.sleep(0.15)

    rows = [r for r in directory() if r["ETF"] == "Y" and r["Test Issue"] == "N"]
    with ThreadPoolExecutor(6) as pool, (folder / "attempts.jsonl").open("a") as log:
        for error in pool.map(fetch, rows):
            if error:
                print(json.dumps(error), file=log, flush=True)
    print(folder, len(list(folder.glob("*.gz"))), limited.is_set())


if __name__ == "__main__":
    fetch_all()
