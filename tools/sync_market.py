"""Download public SPY/BIL daily research inputs and build a versioned SQLite database."""

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import subprocess
import os
import requests
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_paths import DATA  # noqa: E402

NY = ZoneInfo("America/New_York")
SYMBOLS = ("SPY", "BIL")


def urls(end):
    stop = int(datetime.combine(end + timedelta(days=1), time(), NY).timestamp())
    sources = {
        "fred.csv": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500",
        "ssga.xlsx": "https://www.ssga.com/library-content/products/fund-data/etfs/us/spdr-etf-historical-distributions.xlsx",
    }
    for symbol in SYMBOLS:
        sources[f"nasdaq-{symbol}.json"] = (
            f"https://api.nasdaq.com/api/quote/{symbol}/historical?assetclass=etf"
            f"&fromdate=2016-01-01&todate={end}&limit=10000"
        )
        sources[f"yahoo-{symbol}.json"] = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=0"
            f"&period2={stop}&interval=1d&events=div%2Csplits"
        )
    return sources


def download(folder, end):
    manifest = {}
    for name, url in urls(end).items():
        entry = {"url": url}
        try:
            r = requests.get(
                url, timeout=(8, 45), headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
            )
            r.raise_for_status()
            (folder / name).write_bytes(r.content)
            entry["sha256"] = hashlib.sha256(r.content).hexdigest()
        except requests.RequestException as exc:
            retry = subprocess.run(
                ["curl", "-fsSL", "--retry", "2", "--max-time", "45", url], capture_output=True
            )
            if retry.returncode:
                entry["error"] = str(exc)
            else:
                (folder / name).write_bytes(retry.stdout)
                entry["sha256"] = hashlib.sha256(retry.stdout).hexdigest()
        manifest[name] = entry
        print(name, entry.get("error", "downloaded"), flush=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))


def number(value):
    v = float(str(value).replace(",", "").strip())
    if not math.isfinite(v):
        raise ValueError(f"Invalid numeric field {value!r}")
    return v


def us_date(value):
    return datetime.strptime(value, "%m/%d/%Y").date().isoformat()


def build(folder, end):
    manifest = json.loads((folder / "manifest.json").read_text())
    for name in urls(end):
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest[name].get("sha256"):
            raise ValueError(f"Hash mismatch: {name}")
    db = sqlite3.connect(":memory:")
    db.executescript("""
        create table bars(symbol,day,source,open real,high real,low real,close real,volume integer,
          adjusted_close real,primary key(symbol,day,source),check(volume>=0 and low>0 and high>=low and close>0 and open>0));
        create table distributions(symbol,ex_date,record_date,pay_date,dividend real,short_gain real,long_gain real,
          primary key(symbol,ex_date));
        create table benchmark(day primary key,sp500 real check(sp500>0));
        create table splits(symbol,day,numerator real,denominator real,primary key(symbol,day));
        create view daily as
          select y.*, n.close as nasdaq_close, 10000*(y.close/n.close-1) as close_difference_bp,
          b.sp500 from bars y left join bars n on n.symbol=y.symbol and n.day=y.day and n.source='Nasdaq'
          left join benchmark b on y.day=b.day where y.source='Yahoo';
    """)
    for row in csv.DictReader((folder / "fred.csv").read_text().splitlines()):
        if row["SP500"] not in ("", ".") and date.fromisoformat(row["observation_date"]) <= end:
            db.execute(
                "insert into benchmark values(?,?)", (row["observation_date"], number(row["SP500"]))
            )
    book = load_workbook(folder / "ssga.xlsx", read_only=True, data_only=True)
    for row in book.active.values:
        if row[1] in SYMBOLS and us_date(row[3]) <= end.isoformat():
            db.execute(
                "insert into distributions values(?,?,?,?,?,?,?)",
                (row[1], *(us_date(v) for v in row[3:6]), *(number(v or 0) for v in row[6:9])),
            )
    book.close()
    for symbol in SYMBOLS:
        n = json.loads((folder / f"nasdaq-{symbol}.json").read_bytes())["data"]
        y = json.loads((folder / f"yahoo-{symbol}.json").read_bytes())["chart"]["result"][0]
        if n["symbol"] != symbol or y["meta"]["symbol"] != symbol or y["meta"]["currency"] != "USD":
            raise ValueError("Unexpected instrument")
        rows = n["tradesTable"]["rows"]
        if not rows or len(rows) != int(n["totalRecords"]):
            raise ValueError("Incomplete Nasdaq response")
        for row in rows:
            day = us_date(row["date"])
            if day <= end.isoformat():
                db.execute(
                    "insert into bars values(?,?,?,?,?,?,?,?,?)",
                    (
                        symbol,
                        day,
                        "Nasdaq",
                        *(
                            None if k == "volume" and row[k] == "N/A" else number(row[k])
                            for k in ("open", "high", "low", "close", "volume")
                        ),
                        None,
                    ),
                )
        q = y["indicators"]["quote"][0]
        adj = y["indicators"]["adjclose"][0]["adjclose"]
        for ts, *values in zip(
            y["timestamp"],
            *(q[k] for k in ("open", "high", "low", "close", "volume")),
            adj,
            strict=True,
        ):
            day = datetime.fromtimestamp(ts, NY).date()
            if day <= end and all(v is not None for v in values):
                db.execute(
                    "insert into bars values(?,?,?,?,?,?,?,?,?)",
                    (symbol, day.isoformat(), "Yahoo", *map(number, values)),
                )
        for event in y.get("events", {}).get("splits", {}).values():
            day = datetime.fromtimestamp(event["date"], NY).date()
            if day <= end:
                db.execute(
                    "insert into splits values(?,?,?,?)",
                    (symbol, day.isoformat(), event["numerator"], event["denominator"]),
                )
    db.execute("create table snapshot(cutoff text, built_utc text)")
    db.execute(
        "insert into snapshot values(?,?)",
        (end.isoformat(), datetime.now(timezone.utc).isoformat()),
    )
    db.execute("""create view close_review as select *,
        case when nasdaq_close is null then 'single_source'
             when abs(close_difference_bp)>5 then 'review' else 'matched' end as close_status
        from daily""")
    db.commit()
    if db.execute("pragma integrity_check").fetchone() != ("ok",):
        raise ValueError("SQLite integrity check failed")
    target = folder / "market.sqlite"
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as staged:
        stage_path = Path(staged.name)
    try:
        out = sqlite3.connect(stage_path)
        try:
            db.backup(out)
        finally:
            out.close()
        os.replace(stage_path, target)
    finally:
        stage_path.unlink(missing_ok=True)
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--end", type=date.fromisoformat, default=datetime.now(NY).date() - timedelta(days=1)
    )
    args = parser.parse_args()
    root = DATA / "market"
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"{args.end}-", dir=root))
    print(folder, flush=True)
    download(folder, args.end)
    build(folder, args.end)
