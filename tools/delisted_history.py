"""Look up historical price series for dated delisting reports; quarantine ambiguous matches."""

import gzip
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event
from urllib.parse import quote

from bs4 import BeautifulSoup
from equity_history import ROOT, NY, directory

RAW = ROOT / "raw"
DEST = RAW / "delisted-yahoo"
STOP = Event()


def reports():
    existing = {row["Symbol"] for row in directory()}
    for path in sorted(RAW.glob("delistings-*.html")):
        for tr in BeautifulSoup(path.read_bytes(), "html.parser").select("tbody tr"):
            day, symbol, name = [c.get_text(" ", strip=True) for c in tr.select("td")]
            if symbol not in existing:
                yield datetime.strptime(day, "%b %d, %Y").date(), symbol, name


def lookup(report):
    day, symbol, name = report
    if STOP.is_set():
        return
    key = f"{day}_{symbol}"
    if not symbol or "/" in symbol or (DEST / (key + ".json.gz")).exists():
        return
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol.replace('.', '-'), safe='')}?period1=-2208988800&period2={int(datetime.now(NY).timestamp())}&interval=1d&events=div%2Csplits"
    r = subprocess.run(
        ["curl", "-sSL", "--max-time", "25", "-A", "Mozilla/5.0", "-w", "\n%{http_code}", url],
        capture_output=True,
    )
    body, _, status = r.stdout.rpartition(b"\n")
    if status == b"429":
        STOP.set()
    try:
        if status != b"200":
            raise ValueError(status.decode())
        y = json.loads(body)["chart"]["result"][0]
        last = datetime.fromtimestamp(y["timestamp"][-1], NY).date()
        if y["meta"]["instrumentType"] != "EQUITY" or abs(last - day) > timedelta(days=31):
            raise ValueError("date or instrument mismatch")
        (DEST / (key + ".json.gz")).write_bytes(gzip.compress(body))
        result = "candidate_requires_identity_check"
    except (KeyError, IndexError, TypeError, ValueError) as err:
        result = str(err)
    time.sleep(0.4)
    return [day.isoformat(), symbol, name, result]


if __name__ == "__main__":
    DEST.mkdir(exist_ok=True)
    with ThreadPoolExecutor(2) as pool, (DEST / "attempts.jsonl").open("a") as out:
        for item in pool.map(lookup, reports()):
            if item:
                print(json.dumps(item), file=out, flush=True)
