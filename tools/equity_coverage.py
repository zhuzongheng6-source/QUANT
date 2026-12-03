"""Record provenance and generate security-level missing-data reports from the personal warehouse."""

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
from build_equity_database import DB, RAW, ROOT, duckdb, register, yahoo
from equity_reconciliation import nasdaq, reconcile
from equity_history import DATA

SOURCES = {
    "edgar-master.zip": (
        "SEC via University of Notre Dame",
        "https://sraf.nd.edu/sec-edgar-data/master-index-data/",
        "edgar_index;form25_filings",
        "Filed dates and issuer CIK; Form 25 filing is not necessarily the last trading day.",
    ),
    "nasdaq-screener-20261202.json": (
        "Nasdaq stock screener",
        "https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=25000&download=true",
        "nasdaq_screener_snapshot",
        "Observed 2026-12-02 Hong Kong; asOf absent; not a dated daily bar.",
    ),
    "nasdaqtraded.txt": (
        "Nasdaq Trader",
        "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt",
        "listing_snapshot",
        "Current directory; share-type classification inferred from names.",
    ),
    "historical.zip": (
        "Stooq via Borismarjanovic",
        "https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs",
        "stooq_bars;stooq_files",
        "2017 archive; adjustment basis and identity across ticker reuse unverified.",
    ),
    "sec-extracts.zip": (
        "SEC via Vadim Vanak",
        "https://www.kaggle.com/datasets/vadimvanak/sec-financial-statement-data-sets-extracted",
        "sec_mirror_facts;sec_mirror_filings",
        "Processed extract lacks units; issuer-level; retain amendments and accepted timestamps.",
    ),
    "sec-as-filed.zip": (
        "SEC historical archive via Kaggle",
        "https://www.kaggle.com/datasets/securities-exchange-commission/financial-statement-extracts",
        "sec_original_numbers;sec_original_filings",
        "2015Q3–2017Q2; retains XBRL unit and accession.",
    ),
    "historical-assets.zip": (
        "Arandkei",
        "https://www.kaggle.com/datasets/rodas86/arandkei-historical-delisted-assets-archive",
        "arandkei_history",
        "Sample. Provider may substitute close for missing adjusted close.",
    ),
    "crisis.zip": (
        "FinzData",
        "https://www.kaggle.com/datasets/finzdata/us-stocks-2008-2009-with-delisted-companies",
        "finz_companies;finz_prices",
        "Crisis-period sample; last trade date is source-reported.",
    ),
}


def refresh_coverage(db):
    db.execute("""create or replace table equity_coverage as
        with bars as (select symbol,count(*) as bar_rows,count(distinct b.day) as bar_days,
          count(*) filter(where open is null or high is null or low is null or close is null or volume is null or adjusted_close is null) as missing_field_rows,
          count(*) filter(where low<=0 or high<low or volume<0 or adjusted_close<=0 or open not between low and high or close not between low and high) as ohlc_review_rows,
          count(distinct b.day) filter(where c.day is not null) as spy_overlap from yahoo_bars b left join observed_spy_sessions c on b.day=c.day::date group by symbol),
        events as (select symbol,count(*) filter(where kind='dividends') as dividend_records,count(*) filter(where kind='splits') as split_records from yahoo_events group by symbol),
        issuers as (select upper(ticker) symbol,count(distinct cik) as possible_ciks,count(*) as filings_by_ticker from sec_mirror_filings group by 1),
        calendar as (select day::date as day,row_number() over(order by day) as seq from observed_spy_sessions)
        select l.Symbol,l."Security Name" as directory_name,l."Listing Exchange" as exchange_code,l.classification,
        y.name as yahoo_name,y.currency,y.first_bar,y.last_bar,b.bar_rows,b.bar_days,b.missing_field_rows,b.ohlc_review_rows,
        case when hi.seq is not null and lo.seq is not null then hi.seq-lo.seq+1-b.spy_overlap end as missing_spy_sessions_within_span,
        case when y.symbol is not null then 'downloaded' when ey.reason is not null then ey.reason when f.reason is not null then f.reason
             when l.classification='ordinary_candidate' then 'not_downloaded' else 'outside_candidate_filter' end as yahoo_status,
        case when y.symbol is not null then coalesce(dividend_records,0) end as yahoo_dividend_records,
        case when y.symbol is not null then coalesce(split_records,0) end as yahoo_split_records,
        coalesce(i.possible_ciks,0) as possible_ciks_by_ticker,coalesce(i.filings_by_ticker,0) as filings_by_ticker,
        s.rows as historical_stooq_rows_by_ticker
        from listing_snapshot l left join yahoo_sources y on l.Symbol=y.symbol left join bars b on l.Symbol=b.symbol
        left join empty_yahoo ey on ey.symbol=l.Symbol left join events e on l.Symbol=e.symbol left join issuers i on l.Symbol=i.symbol left join stooq_files s on l.Symbol=s.symbol
        left join (select symbol,last(reason) as reason from yahoo_failures group by symbol) f on l.Symbol=f.symbol
        asof left join calendar lo on y.first_bar<=lo.day
        asof left join calendar hi on y.last_bar>=hi.day""")


def coverage(db, folder):
    for table in [
        "source_manifest",
        "yahoo_failures",
        "delisted_attempts",
        "observed_spy_sessions",
        "delisted_yahoo_candidates",
    ]:
        db.execute(f"drop table if exists {table}")
    entries = []
    db.execute("drop table if exists nasdaq_screener_snapshot")
    register(
        db,
        "nasdaq_screener_snapshot",
        pd.DataFrame(
            json.loads((RAW / "nasdaq-screener-20261202.json").read_bytes())["data"]["rows"]
        ),
    )
    db.execute("create table if not exists empty_yahoo(symbol varchar primary key,reason varchar)")

    for f in sorted(RAW.glob("delistings-*.html")):
        year = f.stem.split("-")[-1]
        SOURCES[f.name] = (
            "Stock Analysis",
            f"https://stockanalysis.com/actions/delisted/{year}/",
            "delisting_reports;delisting_page_coverage",
            "Visible public records only; listing venue and instrument type unverified.",
        )
    for name, (source, url, tables, limit) in SOURCES.items():
        f = RAW / name
        with f.open("rb") as inp:
            digest = hashlib.file_digest(inp, "sha256").hexdigest()
        entries.append((name, source, url, tables, limit, digest))
    register(
        db,
        "source_manifest",
        pd.DataFrame(
            entries, columns=["file", "provider", "url", "tables", "limitations", "sha256"]
        ),
    )
    db.execute("create table yahoo_failures(symbol varchar, reason varchar)")
    db.execute(
        "create table delisted_attempts(day date,symbol varchar,name varchar,result varchar)"
    )
    for path, table, n in [
        (folder / "attempts.jsonl", "yahoo_failures", 2),
        (folder / "supplement.jsonl", "yahoo_failures", 2),
        (RAW / "delisted-yahoo/attempts.jsonl", "delisted_attempts", 4),
    ]:
        if path.exists():
            rows = [json.loads(line) for line in path.read_text().splitlines() if line]
            if rows:
                db.executemany("insert into " + table + " values(" + ",".join("?" * n) + ")", rows)
    db.execute(
        "create table delisted_yahoo_candidates(report_day date,symbol varchar,day date,open double,high double,low double,close double,volume bigint,adjusted_close double,source_file varchar)"
    )
    import gzip
    from equity_history import NY

    for f in (RAW / "delisted-yahoo").glob("*.json.gz"):
        y = json.loads(gzip.decompress(f.read_bytes()))["chart"]["result"][0]
        day, symbol = f.name.removesuffix(".json.gz").split("_", 1)
        register(
            db,
            "delisted_yahoo_candidates",
            pd.DataFrame(
                dict(
                    report_day=day,
                    symbol=symbol,
                    day=pd.to_datetime(y["timestamp"], unit="s", utc=True).tz_convert(NY).date,
                    **y["indicators"]["quote"][0],
                    adjusted_close=y["indicators"]["adjclose"][0]["adjclose"],
                    source_file=f.name,
                )
            ),
        )
    etf = sorted((DATA / "market").glob("*/market.sqlite"))[-1]
    with sqlite3.connect(f"file:{etf}?mode=ro", uri=True) as con:
        register(
            db,
            "observed_spy_sessions",
            pd.read_sql_query("select day from daily where symbol='SPY' order by day", con),
        )
    if db.execute(
        "select count(*) from information_schema.tables where table_name='daily_inputs'"
    ).fetchone()[0]:
        db.execute(
            "insert into observed_spy_sessions select distinct day from etf_bars where symbol='SPY' and day not in(select day from observed_spy_sessions)"
        )
    refresh_coverage(db)
    db.execute("""create or replace view historical_coverage as select d.*,s.rows as archived_rows_same_ticker,
        a.result as yahoo_lookup,case when l.symbol is not null then 'also_in_current_directory' else 'unverified' end as identity_status
        from delisting_reports d left join stooq_files s on s.symbol=d.symbol left join listing_snapshot l on l.symbol=d.symbol
        left join (select day,symbol,last(result) as result from delisted_attempts group by day,symbol) a on d.symbol=a.symbol and d.day=a.day""")
    for table in [
        "equity_coverage",
        "close_check_summary",
        "historical_coverage",
        "delisting_page_coverage",
        "source_manifest",
    ]:
        db.execute(f"copy {table} to ? (header,format csv)", [str(ROOT / (table + ".csv"))])


if __name__ == "__main__":
    db = duckdb.connect(str(DB))
    db.execute("set threads=4")
    folder = sorted(RAW.glob("yahoo-????-??-??"))[-1]
    yahoo(db, folder)
    nasdaq(db, RAW / ("nasdaq-" + folder.name[6:]))
    db.begin()
    reconcile(db)
    coverage(db, folder)
    db.commit()
    db.close()
