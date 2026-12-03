"""Materialize field-level source coverage and verify the complete local snapshot."""

import hashlib
import json
import sqlite3
import pandas as pd
from build_equity_database import DB, ROOT, RAW, register, duckdb
from equity_history import DATA


def audit(db):
    folder = sorted(RAW.glob("nasdaq-????-??-??"))[-1]
    missing = {}
    for line in (folder / "attempts.jsonl").read_text().splitlines():
        symbol, reason = json.loads(line)
        if "NoneType" in reason:
            reason = "Nasdaq response contains no trades table"
        missing[symbol] = reason
    db.execute("drop table if exists nasdaq_failures")
    register(
        db, "nasdaq_failures", pd.DataFrame(list(missing.items()), columns=["symbol", "reason"])
    )
    db.execute("""create or replace view security_coverage as select c.*,n.first_nasdaq_bar,n.last_nasdaq_bar,n.nasdaq_rows,
      case when n.symbol is not null then 'downloaded' else coalesce(f.reason,'not requested') end as nasdaq_status,
      s.matched_days,s.review_days,s.max_difference_bp from equity_coverage c
      left join (select symbol,min(day) as first_nasdaq_bar,max(day) as last_nasdaq_bar,count(*) as nasdaq_rows from nasdaq_bars group by symbol) n using(symbol)
      left join nasdaq_failures f using(symbol) left join close_check_summary s using(symbol)""")
    db.execute(
        "copy security_coverage to ? (header,format csv)", [str(ROOT / "security_coverage.csv")]
    )
    db.execute("""create or replace view filing_facts_with_units as select f.cik,f.name,f.form,f.accepted,
      n.adsh,n.tag,n.version,n.coreg,n.ddate,n.qtrs,n.uom,n.value,n.footnote from sec_original_numbers n
      join sec_original_filings f using(adsh,source_quarter)""")
    db.execute("""create or replace view price_history as select symbol,day,open,high,low,close,volume,adjusted_close,
       'Yahoo' as source from yahoo_bars union all select symbol,day,open,high,low,close,volume,null,'Nasdaq' from nasdaq_bars
       union all select symbol,day,open,high,low,close,volume,null,'Stooq archive' from stooq_bars""")
    # A live warehouse already owns the ETF and provenance tables.
    if not db.execute(
        "select count(*) from information_schema.tables where table_name='daily_inputs'"
    ).fetchone()[0]:
        etf = sorted((DATA / "market").glob("*/market.sqlite"))[-1]
        with sqlite3.connect(f"file:{etf}?mode=ro", uri=True) as con:
            for table in ["bars", "distributions", "benchmark", "splits", "snapshot"]:
                db.execute("drop table if exists etf_" + table)
                register(db, "etf_" + table, pd.read_sql_query("select * from " + table, con))
        db.execute("""create or replace table quote_provenance as
          select symbol,'Yahoo' as source,path,sha256 from yahoo_sources union all select symbol,'Nasdaq',path,sha256 from nasdaq_sources""")
    checks = {}

    def query(key, sql):
        checks[key] = db.execute(sql).fetchall()

    query(
        "coverage",
        "select classification,yahoo_status,count(*) from equity_coverage group by all order by 1,2",
    )
    query(
        "bars",
        "select source,count(distinct symbol),count(*),min(day),max(day) from price_history group by source",
    )
    query("yahoo_events", "select kind,count(*) from yahoo_events group by kind")
    query(
        "same_day_check",
        "select count(*),sum(matched_days),sum(review_days) from close_check_summary",
    )
    query(
        "field_quality",
        "select sum(missing_field_rows),sum(ohlc_review_rows),sum(bar_rows-bar_days),sum(missing_spy_sessions_within_span) from equity_coverage",
    )
    query(
        "stale_yahoo",
        "select count(*) from yahoo_sources where last_bar< (select max(day) from yahoo_bars)",
    )
    query(
        "duplicate_nasdaq_keys",
        "select count(*) from (select 1 from nasdaq_bars group by symbol,day having count(*)>1)",
    )
    query(
        "historical_venues_unverified",
        "select count(*), count(distinct symbol),min(day),max(day) from delisting_reports",
    )
    query(
        "public_delistings_coverage",
        "select sum(visible_rows),sum(reported_total) from delisting_page_coverage",
    )
    query("form25", "select count(*),count(distinct cik),min(filed),max(filed) from form25_filings")
    query(
        "delisted_yahoo_candidates",
        "select count(distinct source_file),count(*) from delisted_yahoo_candidates",
    )
    query(
        "filing_coverage",
        "select count(*),count(distinct cik),min(accepted),max(accepted) from sec_mirror_filings",
    )
    query("mirror_facts", "select count(*) from sec_mirror_facts")
    query("unit_specific_records", "select count(*) from sec_original_numbers")
    query(
        "source_sample_checks",
        "select symbol,first_bar,last_bar,bar_rows,matched_days,review_days from security_coverage where symbol in ('AAPL','T','V','BRK.B','TSLA')",
    )
    for table, rawcol in [("yahoo_sources", "path"), ("nasdaq_sources", "path")]:
        for path, digest in db.execute(f"select {rawcol},sha256 from {table}").fetchall():
            f = RAW / path if "/" in path else RAW / ("yahoo-" + folder.name[7:]) / path
            with f.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                    raise ValueError("Checksum mismatch: " + path)
    checks["verified_quote_hashes"] = db.execute(
        "select count(*) from quote_provenance"
    ).fetchone()[0]
    return checks


if __name__ == "__main__":
    db = duckdb.connect(str(DB))
    db.execute("set threads=4")
    db.begin()
    from equity_backtest_quality import update

    results = audit(db)
    update(db)
    db.commit()
    db.execute(
        "copy backtest_quality_by_symbol to ? (header,format csv)",
        [str(ROOT / "backtest_quality_by_symbol.csv")],
    )
    db.close()
    (ROOT / "audit.json").write_text(json.dumps(results, default=str, indent=2))
