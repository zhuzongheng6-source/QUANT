"""Incremental personal US market synchronization. Exchange sessions use New York dates."""

import argparse
import csv
import fcntl
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

from build_equity_database import DB, RAW, ROOT, duckdb, register
from equity_backtest_quality import update
from equity_history import NY, classification, additional_candidate
from daily_disclosures import collect
from sync_market import urls, us_date, number
from openpyxl import load_workbook
from equity_reconciliation import reconcile
from equity_coverage import refresh_coverage

sys.path.append(str(ROOT / "calendar-runtime"))
import exchange_calendars as xc

STATE = ROOT / "daily"
WATCH = STATE / "etfs.txt"
CAL = xc.get_calendar("XNYS")
LOCAL = threading.local()
FAILURE_LOCK = threading.Lock()
TRANSPORT_ERRORS = {}


def target_session(now):
    return CAL.previous_close(pd.Timestamp(now)).tz_convert(NY).date()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


class Throttle(Exception):
    def __init__(self, header):
        try:
            delay = int(header)
        except (ValueError, TypeError):
            try:
                delay = parsedate_to_datetime(header).timestamp() - time.time()
            except (ValueError, TypeError, AttributeError):
                delay = 3600
        self.until = time.time() + max(60, delay)
        super().__init__("来源限流或拒绝访问")


def get(url):
    if not hasattr(LOCAL, "http"):
        LOCAL.http = requests.Session()
        LOCAL.http.headers["User-Agent"] = "Mozilla/5.0 (personal market research)"
    r = LOCAL.http.get(url, timeout=(6, 25))
    if r.status_code in (403, 429):
        raise Throttle(r.headers.get("Retry-After"))
    r.raise_for_status()
    return r.content


def chart(blob, symbol, etf, end):
    obj = json.loads(blob)["chart"]["result"][0]
    m = obj["meta"]
    if m["symbol"].upper() != symbol.replace(".", "-") or m["instrumentType"] != (
        "ETF" if etf else "EQUITY"
    ):
        raise ValueError("证券身份不匹配")
    q = obj["indicators"]["quote"][0]
    rows = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")})
    rows["adjusted_close"] = obj["indicators"]["adjclose"][0]["adjclose"]
    rows["day"] = pd.to_datetime(obj["timestamp"], unit="s", utc=True).tz_convert(NY).date
    rows["symbol"] = symbol
    rows = rows[rows.day <= end]
    if rows.empty or rows.day.duplicated().any():
        raise ValueError("空行情或重复日期")
    events = [
        (symbol, datetime.fromtimestamp(e["date"], NY).date(), kind, json.dumps(e))
        for kind, items in obj.get("events", {}).items()
        for e in items.values()
        if datetime.fromtimestamp(e["date"], NY).date() <= end
    ]
    return rows, events, m


def nasdaq(blob, symbol, end):
    data = json.loads(blob)["data"]
    if not data or str(data.get("symbol") or "").replace("/", ".").upper() != symbol:
        raise ValueError("Nasdaq 无匹配证券")
    rows = pd.DataFrame(data["tradesTable"]["rows"])
    if len(rows) != int(data["totalRecords"]) or rows.empty:
        raise ValueError("Nasdaq 响应不完整")
    rows["day"] = pd.to_datetime(rows.pop("date"), format="%m/%d/%Y").dt.date
    for k in ("open", "high", "low", "close", "volume"):
        rows[k] = pd.to_numeric(
            rows[k]
            .astype("string")
            .str.replace(r"[$,]", "", regex=True)
            .replace({"N/A": None, "--": None, "": None})
        )
    rows["symbol"] = symbol
    if rows.day.duplicated().any():
        raise ValueError("重复日期")
    return rows[rows.day <= end]


def request_job(job, end, dest, blocked):
    source, symbol, etf, start, old_factor, anchor, old_close = job
    file = dest / source / (symbol + ".json.gz")
    if file.exists():
        return job, file, None
    if time.time() < blocked.get(source, 0):
        return job, None, "等待来源恢复"

    def download(start):
        if source == "Yahoo":
            stop = int(pd.Timestamp(end + timedelta(days=1), tz=NY).timestamp())
            first = int(pd.Timestamp(start, tz=NY).timestamp())
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol.replace('.', '-'))}?period1={first}&period2={stop}&interval=1d&events=div%2Csplits%2CcapitalGains"
            blob = get(url)
            rows, events, _ = chart(blob, symbol, etf, end)
            old = rows[rows.day == anchor]
            revised = (
                old_factor
                and not old.empty
                and old.iloc[0].close
                and abs(old.iloc[0].adjusted_close / old.iloc[0].close / old_factor - 1) > 0.00001
            )
            if start.year > 1900 and (
                revised
                or (
                    old_close and not old.empty and abs(old.iloc[0].close / old_close - 1) > 0.00001
                )
                or any(e[1] >= start for e in events)
                or (anchor and old.empty)
            ):
                return download(date(1900, 1, 1))
        else:
            url = f"https://api.nasdaq.com/api/quote/{quote(symbol)}/historical?assetclass={'etf' if etf else 'stocks'}&fromdate={start}&todate={end}&limit=20000"
            blob = get(url)
            rows = nasdaq(blob, symbol, end)
            old = rows[rows.day == anchor]
            if (
                start.year > 1900
                and old_close
                and not old.empty
                and abs(old.iloc[0].close / old_close - 1) > 0.00001
            ):
                return download(date(1900, 1, 1))
        if rows.empty or rows.day.max() < end:
            raise ValueError("最新交易日暂缺")
        return blob

    try:
        atomic(file, gzip.compress(download(start), compresslevel=2))
        with FAILURE_LOCK:
            TRANSPORT_ERRORS.pop(source, None)
        return job, file, None
    except Throttle as e:
        blocked[source] = max(blocked.get(source, 0), e.until)
        return job, None, str(e)
    except (requests.ConnectionError, requests.Timeout) as e:
        with FAILURE_LOCK:
            TRANSPORT_ERRORS[source] = TRANSPORT_ERRORS.get(source, 0) + 1
            if TRANSPORT_ERRORS[source] >= 3:
                blocked[source] = max(blocked.get(source, 0), time.time() + 300)
        return job, None, str(e)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        requests.RequestException,
    ) as e:
        return job, None, str(e)


def snapshot(db, table, frame, keys):
    db.execute("select 1").fetchall()
    db.register("market_delta", frame)
    join = " and ".join("t." + k + "=s." + k for k in keys)
    db.execute(f"delete from {table} t using market_delta s where {join}")
    db.execute(f"insert into {table} by name select * from market_delta")
    db.unregister("market_delta")


def publish(items, end, directory, folder, sec, financial, official):
    baseline = DB.stat()
    stage = ROOT / "daily-staging.duckdb"
    if Path(str(DB) + ".wal").exists():
        raise RuntimeError("数据库正在写入，稍后重试")
    stage.unlink(missing_ok=True)
    Path(str(stage) + ".wal").unlink(missing_ok=True)
    subprocess.run(["cp", "-c", str(DB), str(stage)], check=True)
    db = duckdb.connect(str(stage))
    db.execute("set threads=4")
    db.execute("set memory_limit='3GB'")
    db.execute(
        "create table if not exists daily_inputs(source varchar,symbol varchar,target date,path varchar primary key,sha256 varchar,latest date)"
    )
    done = {r[0] for r in db.execute("select path from daily_inputs").fetchall()}
    event_windows = []
    bars = {}
    events = []
    meta = []
    evidence = []

    def flush():
        for (table, source), frames in bars.items():
            frame = pd.concat(frames, ignore_index=True).drop_duplicates(
                ["symbol", "day"], keep="last"
            )
            if table == "etf_bars":
                frame["source"] = source
                if "adjusted_close" not in frame:
                    frame["adjusted_close"] = None
            snapshot(
                db, table, frame, ["symbol", "day"] + (["source"] if table == "etf_bars" else [])
            )
        if event_windows:
            db.register(
                "event_windows",
                pd.DataFrame(event_windows, columns=["symbol", "first_day", "last_day"]),
            )
            db.execute(
                "delete from yahoo_events e using event_windows w where e.symbol=w.symbol and e.day between w.first_day and w.last_day"
            )
            db.unregister("event_windows")
            event_windows.clear()
        if events:
            ef = pd.DataFrame(events, columns=["symbol", "day", "kind", "details"]).drop_duplicates(
                ["symbol", "day", "kind"], keep="last"
            )
            snapshot(db, "yahoo_events", ef, ["symbol", "day", "kind"])
        if meta:
            db.executemany(
                "insert or replace into yahoo_sources values(?,?,?,?,?,?,?,?,?)", meta
            ).fetchall()
        if evidence:
            db.executemany("insert into daily_inputs values(?,?,?,?,?,?)", evidence).fetchall()
        bars.clear()
        events.clear()
        meta.clear()
        evidence.clear()

    try:
        db.execute(
            "create table if not exists daily_directory_history as select *,current_date as observed from listing_snapshot limit 0"
        )
        if directory:
            db.execute("delete from daily_directory_history where observed=?", [end])
            register(db, "daily_directory_history", pd.DataFrame(directory).assign(observed=end))
            db.execute("delete from listing_snapshot")
            register(db, "listing_snapshot", pd.DataFrame(directory))
        for source, symbol, etf, path, cutoff in items:
            rel = str(path.relative_to(ROOT))
            if rel in done:
                continue
            packed = path.read_bytes()
            blob = gzip.decompress(packed)
            digest = hashlib.sha256(packed).hexdigest()
            if source == "Yahoo":
                rows, acts, m = chart(blob, symbol, etf, cutoff)
                event_windows.append((symbol, rows.day.min(), rows.day.max()))
                events.extend(acts)
                if not etf:
                    first = db.execute(
                        "select first_bar from yahoo_sources where symbol=?", [symbol]
                    ).fetchall()
                    meta.append(
                        (
                            symbol,
                            str(path.relative_to(RAW)),
                            digest,
                            min(first[0][0], rows.day.min()) if first else rows.day.min(),
                            rows.day.max(),
                            len(rows),
                            m.get("currency"),
                            m.get("longName"),
                            m.get("exchangeName"),
                        )
                    )
            else:
                rows = nasdaq(blob, symbol, cutoff)
            table = "etf_bars" if etf else ("yahoo_bars" if source == "Yahoo" else "nasdaq_bars")
            bars.setdefault((table, source), []).append(rows)
            evidence.append((source, symbol, cutoff, rel, digest, rows.day.max()))
            done.add(rel)
            if len(evidence) >= 100:
                flush()
        flush()
        if sec is not None:
            snapshot(db, "edgar_index", sec, ["cik", "form_type", "edgar_path"])
        db.execute(
            "update yahoo_sources as y set rows=b.n,first_bar=b.lo,last_bar=b.hi from (select symbol,count(*) n,min(day) lo,max(day) hi from yahoo_bars group by symbol)b where y.symbol=b.symbol"
        )
        db.execute(
            "insert into observed_spy_sessions select distinct day from etf_bars where symbol='SPY' and day not in(select day from observed_spy_sessions)"
        )
        db.execute(
            "create table if not exists daily_sec_facts(adsh varchar,namespace varchar,tag varchar,uom varchar,start_date varchar,end_date varchar,value varchar)"
        )
        filings, facts = financial
        if filings:
            ff = pd.DataFrame(
                filings,
                columns=[
                    "adsh",
                    "cik",
                    "sic",
                    "form",
                    "period",
                    "accepted",
                    "version",
                    "amendment_adsh",
                    "is_amended",
                    "ticker",
                ],
            )
            snapshot(db, "sec_mirror_filings", ff, ["adsh", "cik"])
            db.register("accessions", ff)
            db.execute("delete from daily_sec_facts where adsh in(select adsh from accessions)")
            db.unregister("accessions")
            fb = pd.DataFrame(
                facts,
                columns=["adsh", "namespace", "tag", "uom", "start_date", "end_date", "value"],
            )
            register(db, "daily_sec_facts", fb[fb.adsh.isin(ff.adsh)].drop_duplicates())
        for table, frame, key in official:
            snapshot(db, table, frame, key)
        db.execute("""create or replace table quote_provenance as
            select symbol,'Yahoo' as source,path,sha256 from yahoo_sources
            union select symbol,'Nasdaq',path,sha256 from nasdaq_sources
            union select symbol,source,regexp_replace(path,'^raw/',''),sha256 from daily_inputs""")
        db.execute("""create or replace view daily_listing_review as
            select h.Symbol,max(h.observed) as last_observed,'absent_from_latest_directory' as review_reason
            from daily_directory_history h where not exists(select 1 from listing_snapshot l where l.Symbol=h.Symbol)
            group by h.Symbol""")
        reconcile(db)
        refresh_coverage(db)
        update(db)
        db.execute("checkpoint")
    finally:
        db.close()
    current = DB.stat()
    if (current.st_ino, current.st_mtime_ns) != (baseline.st_ino, baseline.st_mtime_ns) or Path(
        str(DB) + ".wal"
    ).exists():
        raise RuntimeError("源库已修改，本次暂存未发布")
    stage.replace(DB)


def export_quality(end):
    """Export current coverage from a single read-only published snapshot."""
    with duckdb.connect(str(DB), read_only=True) as db:
        for table in (
            "security_coverage",
            "equity_coverage",
            "close_check_summary",
            "backtest_quality_by_symbol",
        ):
            path = ROOT / (table + ".csv")
            tmp = path.with_suffix(".csv.part")
            db.execute(f"copy {table} to ? (format csv,header)", [str(tmp)])
            tmp.replace(path)
        sources = dict(
            db.execute(
                "select source,count(distinct symbol) from daily_inputs where target=? group by source",
                [end],
            ).fetchall()
        )
        checked = db.execute(
            "select count(distinct symbol) from backtest_daily_returns where day=?", [end]
        ).fetchone()[0]
    return {"session": str(end), "source_counts": sources, "stock_returns_checked": checked}


def run(pilot=False):
    end = target_session(datetime.now(timezone.utc))
    folder = RAW / "daily" / str(end)
    folder.mkdir(parents=True, exist_ok=True)
    status_file = STATE / "status.json"
    old = json.loads(status_file.read_text()) if status_file.exists() else {}
    blocked = old.get("retry_after", {})
    status = {
        "session": str(end),
        "started": datetime.now(timezone.utc).isoformat(),
        "state": "running",
        "retry_after": blocked,
        "last_published": old.get("last_published"),
        "aux_version": old.get("aux_version"),
    }

    def status_save():
        atomic(status_file, json.dumps(status, ensure_ascii=False, indent=2).encode())

    if not WATCH.exists():
        atomic(WATCH, b"SPY\nBIL\n")
    watch = {
        s.strip().upper()
        for s in WATCH.read_text().splitlines()
        if s.strip() and not s.startswith("#")
    }
    watch.add("SPY")  # Its observed sessions are the warehouse quality calendar.
    if not all(re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,20}", s) for s in watch):
        raise ValueError("自选 ETF 文件含非法代码")
    if (
        old.get("session") == str(end)
        and old.get("watch") == sorted(watch)
        and old.get("state") == "complete"
    ):
        return
    status["watch"] = sorted(watch)
    status_save()
    errors = {}

    def cached(name, url, source):
        file = folder / name
        if file.exists():
            return file.read_bytes()
        if blocked.get(source, 0) > time.time():
            raise ValueError("等待重试")
        try:
            blob = get(url)
        except Throttle as e:
            blocked[source] = e.until
            raise
        atomic(file, blob)
        return blob

    try:
        directory_blob = cached(
            "directory.txt",
            "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt",
            "directory",
        )
        rows = [
            r
            for r in csv.DictReader(io.StringIO(directory_blob.decode()), delimiter="|")
            if r["Nasdaq Traded"] == "Y" and r["Symbol"]
        ]
        if len(rows) < 1000 or len({r["Symbol"] for r in rows}) != len(rows):
            raise ValueError("目录不完整")
        directory = [{**r, "classification": classification(r)} for r in rows]
    except Exception as e:
        errors["directory"] = str(e)
        directory = None
    sec = None
    try:
        with duckdb.connect(str(DB), read_only=True) as reader:
            last_index = reader.execute(
                "select coalesce(max(try_cast(filed as date)),?) from edgar_index", [end]
            ).fetchone()[0]
        first_quarter = pd.Period(min(end, last_index) - timedelta(days=7), freq="Q")
        last_quarter = pd.Period(end, freq="Q")
        records = []
        for period in pd.period_range(first_quarter, last_quarter, freq="Q"):
            name = "master.idx" if period == last_quarter else f"master-{period}.idx"
            blob = cached(
                name,
                f"https://www.sec.gov/Archives/edgar/full-index/{period.year}/QTR{period.quarter}/master.idx",
                "sec",
            )
            for line in blob.decode("latin1").splitlines():
                parts = line.split("|")
                if (
                    len(parts) == 5
                    and parts[0].isdigit()
                    and parts[3] <= str(end)
                    and parts[2].startswith(("25", "10-K", "10-Q", "20-F", "40-F"))
                ):
                    records.append(parts)
        if not records:
            raise ValueError("申报索引为空")
        sec = pd.DataFrame(
            records, columns=["cik", "issuer_name", "form_type", "filed", "edgar_path"]
        )
    except Exception as e:
        errors["SEC"] = str(e)
    with duckdb.connect(str(DB), read_only=True) as db:
        rows = directory or db.execute("select * from listing_snapshot").df().to_dict("records")
        stocks = {
            r["Symbol"]
            for r in rows
            if classification(r) == "ordinary_candidate" or additional_candidate(r)
        }
        tagged = {r["Symbol"] for r in rows if r["ETF"] == "Y" and r["Test Issue"] == "N"}
        if watch - tagged:
            raise ValueError("ETF 名录未匹配：" + str(watch - tagged))
        scope = stocks | watch
        financial = collect(db, sec, end, cached, errors)
        if pilot:
            scope &= {"AAPL", "BRK.B", "SPY", "BIL"}
        anchors = {}
        for source, sql in [
            (
                "Yahoo",
                "select symbol,max(day),arg_max(adjusted_close/nullif(close,0),day),arg_max(close,day) from yahoo_bars group by symbol",
            ),
            (
                "Nasdaq",
                "select symbol,max(day),null,arg_max(close,day) from nasdaq_bars group by symbol",
            ),
        ]:
            anchors.update(
                {(source, s): (day, f, c) for s, day, f, c in db.execute(sql).fetchall()}
            )
        anchors.update(
            {
                (src, s): (day, f, c)
                for src, s, day, f, c in db.execute(
                    "select source,symbol,max(day::date),arg_max(adjusted_close/nullif(close,0),day),arg_max(close,day) from etf_bars group by source,symbol"
                ).fetchall()
            }
        )
        published = set()
        if db.execute(
            "select count(*) from information_schema.tables where table_name='daily_inputs'"
        ).fetchone()[0]:
            published = {r[0] for r in db.execute("select path from daily_inputs").fetchall()}
    jobs = []
    for s in sorted(scope, key=lambda s: (s not in watch, s)):
        for src in ("Yahoo", "Nasdaq"):
            day, f, c = anchors.get((src, s), (None, None, None))
            path = folder / src / (s + ".json.gz")
            if str(path.relative_to(ROOT)) in published:
                continue
            start = (
                date(1900, 1, 1)
                if day is None
                else CAL.sessions_window(CAL.date_to_session(day, direction="previous"), -5)[
                    0
                ].date()
                if day >= CAL.first_session.date()
                else day - timedelta(days=10)
            )
            jobs.append((src, s, s in watch, start, f, day, c))
    archive = []
    archive_bad = {}
    for file in sorted(RAW.glob("etf-yahoo-????-??-??/*.json.gz")):
        if str(file.relative_to(ROOT)) in published:
            continue
        sym = file.name.removesuffix(".json.gz")
        cutoff = date.fromisoformat(file.parent.name[10:])
        try:
            if sym not in tagged:
                raise ValueError("当前ETF名录未匹配")
            chart(gzip.decompress(file.read_bytes()), sym, True, cutoff)
            archive.append(("Yahoo", sym, True, file, cutoff))
        except Exception as e:
            archive_bad[sym] = str(e)
    official = []
    try:
        wb = load_workbook(
            io.BytesIO(cached("ssga.xlsx", urls(end)["ssga.xlsx"], "SSGA")),
            read_only=True,
            data_only=True,
        )
        records = [
            (r[1], *(us_date(v) for v in r[3:6]), *(number(v or 0) for v in r[6:9]))
            for r in wb.active.values
            if r[1] in watch and us_date(r[3]) <= str(end)
        ]
        wb.close()
        if records:
            official.append(
                (
                    "etf_distributions",
                    pd.DataFrame(
                        records,
                        columns=[
                            "symbol",
                            "ex_date",
                            "record_date",
                            "pay_date",
                            "dividend",
                            "short_gain",
                            "long_gain",
                        ],
                    ),
                    ["symbol", "ex_date"],
                )
            )
    except Exception as e:
        errors["SSGA"] = str(e)
    try:
        index = pd.read_csv(
            io.BytesIO(
                cached(
                    "fred.csv",
                    urls(end)["fred.csv"] + "&cosd=" + str(end - timedelta(days=365)),
                    "FRED",
                )
            ),
            na_values=["."],
        ).dropna()
        index.columns = ["day", "sp500"]
        official.append(("etf_benchmark", index[index.day <= str(end)], ["day"]))
    except Exception as e:
        errors["FRED"] = str(e)
    items = []
    with ThreadPoolExecutor(6) as pool:
        for job, file, error in pool.map(lambda j: request_job(j, end, folder, blocked), jobs):
            src, s, etf, *_ = job
            if error:
                errors[src + "/" + s] = error
            else:
                items.append((src, s, etf, file, end))
            if (len(items) + len(errors)) % 100 == 0:
                status.update(success=len(items), failed=len(errors), queued=len(jobs))
                status_save()
    fingerprint = hashlib.sha256(str(end).encode())
    for name in ("directory.txt", "master.idx", "ssga.xlsx", "fred.csv"):
        file = folder / name
        if file.exists():
            with file.open("rb") as stream:
                fingerprint.update(hashlib.file_digest(stream, "sha256").digest())
    fingerprint.update(",".join(sorted(watch)).encode())
    aux_version = fingerprint.hexdigest()
    if items or archive or financial[0] or old.get("aux_version") != aux_version:
        publish(archive + items, end, directory, folder, sec, financial, official)
    coverage = export_quality(end)
    atomic(STATE / "coverage.json", json.dumps(coverage).encode())
    atomic(
        folder / "failures.json",
        json.dumps({"requests": errors, "archive": archive_bad}, ensure_ascii=False).encode(),
    )
    status.update(
        state="pilot" if pilot else ("partial" if errors else "complete"),
        success=len(items),
        awaiting_review=sum(
            1 for s in scope if any(src + "/" + s in errors for src in ("Yahoo", "Nasdaq"))
        ),
        sec_filings=len(financial[0]),
        aux_version=aux_version,
        cached_etfs=len(archive),
        archive_review=len(archive_bad),
        failed=len(errors),
        universe=len(scope),
        finished=datetime.now(timezone.utc).isoformat(),
        financial_index="同步成功" if sec is not None else errors.get("SEC"),
    )
    status["last_published"] = {
        k: status.get(k)
        for k in (
            "session",
            "finished",
            "success",
            "failed",
            "awaiting_review",
            "sec_filings",
            "financial_index",
        )
    }
    status_save()
    print(json.dumps(status, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(0)
        try:
            run(args.pilot)
        except Exception as exc:
            path = STATE / "status.json"
            status = json.loads(path.read_text()) if path.exists() else {}
            status.update(state="failed", error=str(exc))
            atomic(path, json.dumps(status, ensure_ascii=False).encode())
            raise
