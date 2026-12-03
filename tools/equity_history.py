"""Fetch Yahoo daily history for ordinary-share candidates in a Nasdaq directory snapshot."""

import csv
import gzip
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, time as day_time
from pathlib import Path
from threading import Event
from urllib.parse import quote
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_paths import DATA

ROOT = DATA / "us-equities"
NY = ZoneInfo("America/New_York")


def classification(row):
    name = row["Security Name"].lower()
    if row["ETF"] == "Y" or row["Test Issue"] == "Y":
        return "fund_or_test"
    if re.search(
        r"\b(preferred|warrants?|rights?|units?|notes?|debentures?|depositary shares|fund)\b", name
    ):
        return "instrument_review"
    if re.search(
        r"\b(common|ordinary) (stock|shares?)\b|shares of beneficial interest|capital stock", name
    ):
        return "ordinary_candidate"
    return "instrument_review"


def additional_candidate(row):
    # Some directory names omit the instrument suffix, including AT&T and Visa.
    name = row["Security Name"].lower()
    excluded = r"\b(preferred|preference|pfd|warrants?|rights?|units?|notes?|bonds?|debentures?|adrs?|adss?|depositary|depository|fund|etns?|etfs?|certificates?|limited partner)\b"
    return (
        classification(row) == "instrument_review"
        and "$" not in row["Symbol"]
        and not re.search(excluded, name)
    )


def directory():
    with (ROOT / "raw/nasdaqtraded.txt").open() as f:
        return [
            r for r in csv.DictReader(f, delimiter="|") if r["Symbol"] and r["Nasdaq Traded"] == "Y"
        ]


def main():
    now = datetime.now(NY)
    end = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
    stop = int(datetime.combine(end + timedelta(days=1), day_time(), NY).timestamp())
    dest = ROOT / "raw" / f"yahoo-{end}"
    dest.mkdir(parents=True, exist_ok=True)
    halt = Event()

    def fetch(symbol):
        path = dest / (symbol + ".json.gz")
        if path.exists() or halt.is_set():
            return
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol.replace('.', '-'), safe='')}?period1=-2208988800&period2={stop}&interval=1d&events=div%2Csplits"
        r = subprocess.run(
            ["curl", "-sSL", "--max-time", "35", "-A", "Mozilla/5.0", "-w", "\n%{http_code}", url],
            capture_output=True,
        )
        body, _, status = r.stdout.rpartition(b"\n")
        try:
            if status == b"429":
                halt.set()
            if status != b"200":
                raise ValueError(status.decode() or "network failure")
            result = json.loads(body)["chart"]["result"][0]
            if (
                result["meta"]["symbol"].upper() != symbol.replace(".", "-").upper()
                or result["meta"]["instrumentType"] != "EQUITY"
            ):
                raise ValueError("identity mismatch")
            temp = path.with_suffix(".tmp")
            temp.write_bytes(gzip.compress(body, compresslevel=2))
            temp.replace(path)
        except (TypeError, IndexError, KeyError, ValueError) as exc:
            return symbol, str(exc)
        finally:
            time.sleep(0.3)

    supplement = "--supplement" in sys.argv
    symbols = [
        r["Symbol"]
        for r in directory()
        if (additional_candidate(r) if supplement else classification(r) == "ordinary_candidate")
    ]
    with (
        ThreadPoolExecutor(4) as workers,
        (dest / ("supplement.jsonl" if supplement else "attempts.jsonl")).open("a") as log,
    ):
        for result in workers.map(fetch, symbols):
            if result:
                print(json.dumps(result), file=log, flush=True)
    print(dest, len(list(dest.glob("*.gz"))), "rate_limited", halt.is_set())


if __name__ == "__main__":
    main()
