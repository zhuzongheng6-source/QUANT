"""Build a private source-separated DuckDB. Run after fetching the raw archives."""

import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

from equity_history import ROOT, classification, directory, NY

sys.path.insert(0, str(ROOT / "runtime"))
import duckdb

RAW = ROOT / "raw"
DB = ROOT / "equities.duckdb"


def register(db, table, frame):
    db.register("incoming", frame)
    db.execute(f"create table if not exists {table} as select * from incoming limit 0")
    db.execute(f"insert into {table} by name select * from incoming")
    db.unregister("incoming")


def build_base(db, tmp):
    register(
        db,
        "listing_snapshot",
        pd.DataFrame([{**row, "classification": classification(row)} for row in directory()]),
    )
    events, pages = [], []
    for file in sorted(RAW.glob("delistings-*.html")):
        html = file.read_text()
        entries = BeautifulSoup(html, "html.parser").select("tbody tr")
        total = re.search(r"fullCount:(\d+)", html)
        pages.append((file.name, len(entries), int(total[1]) if total else None))
        for tr in entries:
            cells = [td.get_text(" ", strip=True) for td in tr.select("td")]
            if len(cells) == 3:
                events.append((pd.to_datetime(cells[0]).date(), *cells[1:], file.name))
    register(
        db,
        "delisting_reports",
        pd.DataFrame(events, columns=["day", "symbol", "name", "source_file"]),
    )
    register(
        db,
        "delisting_page_coverage",
        pd.DataFrame(pages, columns=["source_file", "visible_rows", "reported_total"]),
    )
    with zipfile.ZipFile(RAW / "historical.zip") as z:
        coverage = []
        with (tmp / "stooq.csv").open("wb") as output:
            output.write(b"symbol,day,open,high,low,close,volume,openint\n")
            for name in z.namelist():
                if not name.startswith("Stocks/") or not name.endswith(".txt"):
                    continue
                symbol = Path(name).name.split(".us.txt")[0].upper()
                lines = z.read(name).splitlines()[1:]
                prefix = symbol.encode() + b","
                output.writelines(prefix + line + b"\n" for line in lines if line)
                coverage.append((symbol, name, len(lines)))
        db.execute(
            "create table stooq_bars as select * from read_csv(?,sample_size=-1)",
            [str(tmp / "stooq.csv")],
        )
        register(db, "stooq_files", pd.DataFrame(coverage, columns=["symbol", "member", "rows"]))
    with zipfile.ZipFile(RAW / "sec-extracts.zip") as z:
        for name in ["facts.parquet", "submissions.csv"]:
            with z.open(name) as src, (tmp / name).open("wb") as out:
                shutil.copyfileobj(src, out)
        db.execute(
            "create table sec_mirror_facts as select * from read_parquet(?)",
            [str(tmp / "facts.parquet")],
        )
        db.execute(
            "create table sec_mirror_filings as select * from read_csv(?,all_varchar=true)",
            [str(tmp / "submissions.csv")],
        )
    with zipfile.ZipFile(RAW / "sec-as-filed.zip") as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            payload = json.loads(z.read(name))
            for key, table in [
                ("num.txt", "sec_original_numbers"),
                ("sub.txt", "sec_original_filings"),
            ]:
                path = tmp / key
                path.write_text(payload[key])
                sql = "select *, ? as source_quarter from read_csv(?,delim='\\t',quote='',all_varchar=true,strict_mode=false,null_padding=true)"
                db.execute(
                    "create table if not exists " + table + " as " + sql + " limit 0",
                    [name, str(path)],
                )
                db.execute("insert into " + table + " by name " + sql, [name, str(path)])
    with zipfile.ZipFile(RAW / "crisis.zip") as z:
        for file, table in [
            ("companies.csv", "finz_companies"),
            ("prices_2008_2009.csv", "finz_prices"),
        ]:
            register(db, table, pd.read_csv(z.open(file)))
    with zipfile.ZipFile(RAW / "historical-assets.zip") as z:
        for file in z.namelist():
            if file.endswith(".csv"):
                frame = pd.read_csv(z.open(file), dtype=str)
                frame.columns = frame.columns.str.upper()
                common = ["TICKER", "DATE", "OPEN", "HIGH", "LOW", "CLOSE", "ADJ_CLOSE", "VOLUME"]
                register(
                    db, "arandkei_history", frame.reindex(columns=common).assign(source_file=file)
                )


def yahoo(db, folder):
    db.execute(
        "create table if not exists yahoo_bars(symbol varchar,day date,open double,high double,low double,close double,volume bigint,adjusted_close double)"
    )
    db.execute(
        "create table if not exists yahoo_events(symbol varchar,day date,kind varchar,details varchar)"
    )
    db.execute(
        "create table if not exists yahoo_sources(symbol varchar primary key,path varchar,sha256 varchar,first_bar date,last_bar date,rows bigint,currency varchar,name varchar,venue varchar)"
    )
    done = dict(db.execute("select symbol,path from yahoo_sources").fetchall())
    files = sorted(folder.glob("*.json.gz"))
    cutoff = folder.name.removeprefix("yahoo-")
    newer = {
        r[0]
        for r in db.execute(
            "select symbol from yahoo_sources where last_bar>?::date", [cutoff]
        ).fetchall()
    }
    for start in range(0, len(files), 100):
        frames, events, sources = [], [], []
        for f in files[start : start + 100]:
            symbol = f.name.removesuffix(".json.gz")
            if symbol in newer or done.get(symbol) == str(f.relative_to(folder.parent)):
                continue
            blob = f.read_bytes()
            y = json.loads(gzip.decompress(blob))["chart"]["result"][0]
            if not y.get("timestamp") or not y["indicators"].get("adjclose"):
                db.execute(
                    "create table if not exists empty_yahoo(symbol varchar primary key,reason varchar)"
                )
                db.execute(
                    "insert or replace into empty_yahoo values(?,?)",
                    [symbol, "no timestamps or no adjusted series"],
                )
                continue
            q = y["indicators"]["quote"][0]
            days = pd.to_datetime(y["timestamp"], unit="s", utc=True).tz_convert(NY).date
            frame = pd.DataFrame(
                dict(
                    symbol=symbol,
                    day=days,
                    **{k: q[k] for k in ("open", "high", "low", "close", "volume")},
                    adjusted_close=y["indicators"]["adjclose"][0]["adjclose"],
                )
            )
            frame = frame[frame.day <= datetime.fromisoformat(cutoff).date()]
            frames.append(frame)
            for kind, items in y.get("events", {}).items():
                for e in items.values():
                    day = datetime.fromtimestamp(e["date"], NY).date()
                    if day.isoformat() <= cutoff:
                        events.append((symbol, day, kind, json.dumps(e)))
            m = y["meta"]
            sources.append(
                (
                    symbol,
                    str(f.relative_to(folder.parent)),
                    hashlib.sha256(blob).hexdigest(),
                    frame.day.min(),
                    frame.day.max(),
                    len(frame),
                    m.get("currency"),
                    m.get("longName"),
                    m.get("exchangeName"),
                )
            )
        if frames:
            db.begin()
            for symbol, *_ in sources:
                if symbol in done:
                    for table in ("yahoo_bars", "yahoo_events", "yahoo_sources"):
                        db.execute(f"delete from {table} where symbol=?", [symbol])
            register(db, "yahoo_bars", pd.concat(frames, ignore_index=True))
            if events:
                db.executemany("insert into yahoo_events values(?,?,?,?)", events)
            db.executemany("insert into yahoo_sources values(?,?,?,?,?,?,?,?,?)", sources)
            db.commit()


if __name__ == "__main__":
    db = duckdb.connect(str(DB))
    db.execute("set threads=4")
    db.execute("set memory_limit='3GB'")
    if not db.execute(
        "select count(*) from information_schema.tables where table_name='listing_snapshot'"
    ).fetchone()[0]:
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            db.begin()
            build_base(db, Path(temp))
            db.commit()
    yahoo(db, sorted(RAW.glob("yahoo-????-??-??"))[-1])
    db.close()
