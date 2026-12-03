"""Import Nasdaq's source quotes and calculate same-date close differences in bp."""

import gzip
import hashlib
import json
import pandas as pd
from build_equity_database import register


def nasdaq(db, folder):
    db.execute(
        "create table if not exists nasdaq_bars(symbol varchar,day date,open double,high double,low double,close double,volume bigint)"
    )
    db.execute(
        "create table if not exists nasdaq_sources(symbol varchar primary key,path varchar,sha256 varchar)"
    )
    done = dict(db.execute("select symbol,path from nasdaq_sources").fetchall())
    newer = {
        r[0]
        for r in db.execute(
            "select distinct symbol from nasdaq_bars where day>?::date", [folder.name[7:]]
        ).fetchall()
    }
    files = sorted(folder.glob("*.json.gz"))
    for start in range(0, len(files), 100):
        frames, meta = [], []
        for f in files[start : start + 100]:
            symbol = f.name.removesuffix(".json.gz")
            if symbol in newer or done.get(symbol) == str(f.relative_to(folder.parent)):
                continue
            b = f.read_bytes()
            rows = json.loads(gzip.decompress(b))["data"]["tradesTable"]["rows"]
            frames.append(pd.DataFrame(rows).assign(symbol=symbol))
            meta.append((symbol, str(f.relative_to(folder.parent)), hashlib.sha256(b).hexdigest()))
        if not frames:
            continue
        frame = pd.concat(frames, ignore_index=True).rename(columns={"date": "day"})
        frame.day = pd.to_datetime(frame.day, format="%m/%d/%Y").dt.date
        frame = frame[frame.day.astype(str) <= folder.name[7:]]
        for field in ("open", "high", "low", "close", "volume"):
            frame[field] = pd.to_numeric(
                frame[field]
                .str.strip()
                .str.removeprefix("$")
                .str.replace(",", "", regex=False)
                .replace({"N/A": None, "--": None, "": None}),
                errors="raise",
            )
        db.begin()
        for symbol, _, _ in meta:
            if symbol in done:
                db.execute("delete from nasdaq_bars where symbol=?", [symbol])
                db.execute("delete from nasdaq_sources where symbol=?", [symbol])
        register(db, "nasdaq_bars", frame)
        db.executemany("insert into nasdaq_sources values(?,?,?)", meta)
        db.commit()


def reconcile(db):
    db.execute("""create or replace view matched_closes as select y.symbol,y.day,
        y.close as yahoo_close,n.close as nasdaq_close,
        10000*(y.close/nullif(n.close,0)-1) as difference_bp from yahoo_bars y
        join nasdaq_bars n using(symbol,day) where y.close>0 and n.close>0""")
    db.execute("""create or replace table close_check_summary as
       select symbol,count(*) matched_days,min(day) first_match,max(day) last_match,
         count(*) filter(where abs(difference_bp)>5) as review_days,
         max(abs(difference_bp)) max_difference_bp
       from matched_closes group by symbol""")
