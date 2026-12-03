"""Read-only company lookup in the user's local DuckDB snapshot."""

from datetime import date
import math
import re
import sys

from workspace_paths import CODE_ROOT, DATA


def lookup(params):
    symbol = params.get("symbol", "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.^_-]{0,31}", symbol):
        raise ValueError("请输入有效股票代码")
    start, end = (date.fromisoformat(params.get(k, "")) for k in ("start", "end"))
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    path = DATA / "us-equities/equities.duckdb"
    if not path.is_file():
        raise FileNotFoundError("个人工作区尚未配置美股数据库")
    try:
        import duckdb
    except ImportError:
        runtime = str(CODE_ROOT / "data/us-equities/runtime")
        if runtime not in sys.path:
            sys.path.append(runtime)
        import duckdb

    def safe(value):
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value

    with duckdb.connect(str(path), read_only=True) as db:

        def table(sql, args):
            result = db.execute(sql, args)
            return {
                "columns": [c[0] for c in result.description],
                "rows": [[safe(v) for v in row] for row in result.fetchall()],
            }

        span = [symbol, start, end]
        filings = """select * from sec_mirror_filings where upper(ticker)=?
                      and cast(accepted as date)<=?"""
        eligible = f"""select * from ({filings}) union all by name
            select cast(try_cast(replace(o.adsh,'-','') as bigint) as varchar) as adsh,
                   o.cik,o.form,o.period,o.accepted from sec_original_filings o
            where o.cik in (select cik from ({filings})) and try_cast(o.accepted as timestamp)::date<=?
            and not exists (select 1 from sec_mirror_filings m where try_cast(m.adsh as bigint)=try_cast(replace(o.adsh,'-','') as bigint))"""
        filing_args = [symbol, end, symbol, end, end]
        if params.get("filing"):
            args = [*filing_args, params["filing"]]
            if not db.execute(f"select 1 from ({eligible}) where adsh=?", args).fetchone():
                raise ValueError("所选申报不属于此查询")
            details = {
                "原始申报数值（含单位）": table(
                    """select tag,version,ddate,qtrs,coreg,uom,value,footnote from sec_original_numbers
                    where try_cast(replace(adsh,'-','') as bigint)=try_cast(? as bigint) order by tag,ddate""",
                    args[-1:],
                ),
                "镜像财报项目（单位未提供）": table(
                    'select tag,start,"end",value from sec_mirror_facts where adsh=try_cast(? as bigint) order by tag,"end"',
                    args[-1:],
                ),
            }
            if db.execute(
                "select count(*) from information_schema.tables where table_name='daily_sec_facts'"
            ).fetchone()[0]:
                details["SEC 更新项目（含单位）"] = table(
                    "select tag,namespace,start_date,end_date,uom,value from daily_sec_facts where adsh=? order by tag,end_date",
                    args[-1:],
                )
            return details
        result = {}
        result["证券档案（当前快照）"] = table(
            "select * from security_coverage where symbol=?", [symbol]
        )
        result["公司概况（当前快照）"] = table(
            "select * from nasdaq_screener_snapshot where replace(symbol,'/','.')=?", [symbol]
        )
        result["行情与单日收益"] = table(
            """select p.day,p.source,p.open,p.high,p.low,p.close,p.adjusted_close,p.volume,
                q.research_return,q.return_status from price_history p left join research_day_quality q using(symbol,day)
                where p.symbol=? and p.day between ? and ? order by p.day desc,p.source""",
            span,
        )
        result["公司行动"] = table(
            "select day,kind,details from yahoo_events where symbol=? and day between ? and ? order by day desc",
            span,
        )
        result["收盘价差复核"] = table(
            "select day,yahoo_close,nasdaq_close,difference_bp,reason from close_gap_evidence where symbol=? and day between ? and ? order by day desc",
            span,
        )
        result["退市线索（身份待核实）"] = table(
            "select * from historical_coverage where symbol=? and day<=?", [symbol, end]
        )
        for name, sql in [
            (
                "退市候选行情",
                "select * from delisted_yahoo_candidates where symbol=? and day between ? and ? order by day desc",
            ),
            (
                "Finz 历史行情",
                "select * from finz_prices where symbol=? and try_cast(date as date) between ? and ? order by date desc",
            ),
            (
                "Arandkei 历史行情",
                "select * from arandkei_history where ticker=? and try_strptime(date,'%Y%m%d') between ? and ? order by date desc",
            ),
            (
                "ETF 行情",
                "select * from etf_bars where symbol=? and day::date between ? and ? order by day desc",
            ),
            (
                "ETF 分配",
                "select * from etf_distributions where symbol=? and ex_date::date between ? and ? order by ex_date desc",
            ),
        ]:
            result[name] = table(sql, span)
        result["已披露财报"] = table(
            f"select accepted,form,period,cik,adsh from ({eligible}) order by accepted desc",
            filing_args,
        )
        result["来源文件与指纹"] = table("select * from quote_provenance where symbol=?", [symbol])
        result["已复核公司行动"] = table(
            "select * from reviewed_corporate_actions where symbol=? and first_post_event_session between ? and ?",
            span,
        )
        result["历史证券存续线索"] = table("select * from finz_companies where ticker=?", [symbol])
        result["历史申报索引（按候选 CIK）"] = table(
            f"""select distinct filed,issuer_name,form_type,cik,edgar_path from edgar_index
           where cik in (select cik from ({filings})) and try_cast(filed as date)<=? order by filed desc""",
            [symbol, end, end],
        )
        etf_day = db.execute(
            "select max(day)::date from etf_bars where symbol=?", [symbol]
        ).fetchone()[0]
        returns = "backtest_daily_returns"
        if etf_day:
            # Connection-local computation; keep ETF and historical equity identities separate.
            db.execute(
                """create temporary table eligible_etf_returns as
              with sessions as (select day::date as day,lag(day::date) over(order by day) prev from observed_spy_sessions),
              bars as (select y.day::date as day,y.adjusted_close as adj,y.close as yc,n.close as nc
                from etf_bars y join etf_bars n using(symbol,day)
                where y.symbol=? and y.source='Yahoo' and n.source='Nasdaq'
                and y.low>0 and n.low>0 and y.volume>0 and n.volume>0
                and y.open between y.low and y.high and y.close between y.low and y.high
                and n.open between n.low and n.high and n.close between n.low and n.high
                and y.adjusted_close>0 and abs(y.close/n.close-1)<=0.0005),
              events as (select day::date as day from yahoo_events where symbol=?
                 union select ex_date::date from etf_distributions where symbol=?
                 union select day::date from etf_splits where symbol=?)
              select ? as symbol,s.day,b.adj/p.adj-1 as research_return
              from sessions s join bars b on b.day=s.day join bars p on p.day=s.prev
              where not exists(select 1 from events e where e.day=s.day)
              and abs((b.adj/p.adj)/(b.yc/p.yc)-1)<=0.0001
              and abs((b.adj/p.adj)/(b.nc/p.nc)-1)<=0.0005""",
                [symbol] * 5,
            )
            returns = "eligible_etf_returns"
        n, valid, growth, vol = db.execute(
            f"""select count(*),count(r.research_return),product(1+r.research_return)-1,
            stddev_samp(r.research_return)*sqrt(252) from observed_spy_sessions c left join {returns} r
            on r.symbol=? and r.day=c.day::date where c.day::date between ? and ?""",
            span,
        ).fetchone()
        lo, hi = db.execute(
            "select min(day)::date,max(day)::date from observed_spy_sessions"
        ).fetchone()
        complete = lo <= start <= end <= hi and n > 0 and n == valid
        latest = db.execute(
            "select max(day),max(day) filter(where research_return is not null) from research_day_quality where symbol=?",
            [symbol],
        ).fetchone()
        if etf_day:
            latest = (
                etf_day,
                db.execute("select max(day) from eligible_etf_returns").fetchone()[0],
            )
        latest_price = max((x for x in (latest[0], etf_day) if x), default=None)
        return dict(
            tables=result,
            days=n,
            usable=valid,
            growth=safe(growth) if complete else None,
            vol=safe(vol) if complete else None,
            calendar_end=str(hi),
            latest_price=safe(latest_price),
            latest_checked=safe(latest[1]),
            latest_filing=db.execute(
                "select max(accepted) from sec_mirror_filings where upper(ticker)=?", [symbol]
            ).fetchone()[0],
        )
