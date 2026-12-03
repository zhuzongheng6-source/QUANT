"""Classify daily close evidence and adjacent-session research returns in the personal DuckDB."""

from build_equity_database import DB, ROOT, duckdb


def update(db):
    db.execute("""create or replace table reviewed_corporate_actions as select * from (values
       ('MDWD', date '2022-12-20', '1-for-7 reverse split', 'Pre-event close ratio 7; post-event ratio 1',
        'https://www.sec.gov/Archives/edgar/data/1593984/000117891322004374/zk2228907.htm'),
       ('T', date '2022-04-11', 'WarnerMedia distribution', 'Price-ratio break coincides with distribution; vendor formulas unconfirmed',
        'https://www.sec.gov/Archives/edgar/data/732717/000073271722000030/t-20220408.htm')
       ) as cases(symbol,first_post_event_session,event,evidence,source_url)""")
    db.execute("""create or replace table close_gap_evidence as
      with events as (select symbol,day,product(json_extract(details,'$.denominator')::double /
          nullif(json_extract(details,'$.numerator')::double,0)) as factor
          from yahoo_events where kind='splits' group by symbol,day),
      factors as (select *,product(factor) over(partition by symbol order by day desc rows unbounded preceding) as cumulative from events),
      ratios as (select m.*,yahoo_close/nasdaq_close as ratio,
        lag(yahoo_close/nasdaq_close) over w as before_ratio,lead(yahoo_close/nasdaq_close) over w as after_ratio,
        lag(day) over w as before_day,lead(day) over w as after_day
        from matched_closes m window w as(partition by symbol order by day))
      select r.*,f.day as next_action_day,f.factor,f.cumulative,
        case when abs(difference_bp)<=5 then 'within_5bp'
        when abs(10000*(ratio/nullif(f.factor,0)-1))<=5 or abs(10000*(ratio/nullif(f.cumulative,0)-1))<=5 then 'reported_factor_fit'
        when abs(yahoo_close-nasdaq_close)<=0.005001 then 'within_half_cent'
        when before_ratio is not null and after_ratio is not null and abs(ratio/before_ratio-1)<=0.0005
            and abs(ratio/after_ratio-1)<=0.0005 and after_day-before_day<=10 then 'persistent_ratio'
        when abs(before_ratio-1)<=0.0005 and abs(after_ratio-1)<=0.0005 and after_day-before_day<=10 then 'isolated_gap'
        else 'unresolved' end as reason
      from ratios r asof left join factors f on r.symbol=f.symbol and r.day<f.day
      where abs(difference_bp)>5""")
    db.execute("""create or replace table research_day_quality as
       with calendar as (select day::date as day,lag(day::date) over(order by day) as prev_session from observed_spy_sessions),
       quotes as (select coalesce(y.symbol,n.symbol) as symbol,coalesce(y.day,n.day) as day,
          y.close as yc,n.close as nc,y.adjusted_close as adj, n.volume as nv,y.volume as yv,
          y.close between y.low and y.high and y.open between y.low and y.high and y.low>0
          and n.close between n.low and n.high and n.open between n.low and n.high and n.low>0 as valid_range
          from yahoo_bars y full join nasdaq_bars n using(symbol,day)),
       statuses as (select q.*,c.prev_session,e.day is not null as action_day,
        case when yc is null or nc is null then 'missing_comparable_close'
          when not coalesce(yc>0 and nc>0 and isfinite(yc) and isfinite(nc),false) then 'invalid_close'
          when abs(10000*(yc/nc-1))>5 then 'source_gap'
          when not coalesce(valid_range and nv>0 and yv>0,false) then 'bar_quality'
          when s.currency is distinct from 'USD' or sc.classification is distinct from 'ordinary_candidate'
             or sc.possible_ciks_by_ticker>1 then 'identity_or_currency_review'
          when c.day is null then 'session_unverified'
          else 'price_research_ok' end as close_status
        from quotes q left join calendar c using(day) left join yahoo_sources s using(symbol)
        left join equity_coverage sc using(symbol)
        left join (select distinct symbol,day from yahoo_events) e using(symbol,day)),
       prior as (select *,lag(day) over w as prior_day,lag(close_status) over w as prior_status,
          lag(yc) over w as prior_y,lag(nc) over w as prior_n,lag(adj) over w as prior_adj
          from statuses window w as(partition by symbol order by day)),
       flagged as (select *,case when close_status<>'price_research_ok' then close_status
           when prior_status is distinct from 'price_research_ok' or prev_session is null or prior_day is distinct from prev_session then 'previous_session_review'
           when action_day then 'corporate_action_review'
           when adj is null or prior_adj is null or not isfinite(adj) or not isfinite(prior_adj) or least(adj,prior_adj)<=0 then 'adjustment_missing'
           when abs(10000*((adj/prior_adj)/(yc/prior_y)-1))>1 then 'adjustment_step_review'
           when abs(10000*((adj/prior_adj)/(nc/prior_n)-1))>5 then 'return_disagreement'
           else 'daily_return_ok' end as return_status from prior)
       select symbol,day,prior_day,close_status,return_status,
         case when close_status='price_research_ok' then yc end as research_close_usd,
         case when return_status='daily_return_ok' then adj/prior_adj-1 end as research_return
         from flagged""")
    db.execute("""create or replace view backtest_daily_returns as select symbol,prior_day,day,research_return
      from research_day_quality where return_status='daily_return_ok'""")
    db.execute("""create or replace table backtest_quality_by_symbol as select symbol,count(*) as source_dates,
      count(research_close_usd) as usable_closes,count(research_return) as usable_returns,
      count(*)-count(research_return) as returns_requiring_review from research_day_quality group by symbol""")
    expected = db.execute(
        "select count(*) from matched_closes where abs(difference_bp)>5"
    ).fetchone()[0]
    actual = db.execute("select count(*) from close_gap_evidence").fetchone()[0]
    if expected != actual:
        raise ValueError("Mismatch coverage differs from source rows")
    if db.execute(
        "select count(*) from backtest_daily_returns where prior_day>=day or not isfinite(research_return)"
    ).fetchone()[0]:
        raise ValueError("Invalid research return")


if __name__ == "__main__":
    db = duckdb.connect(str(DB))
    db.execute("set threads=4")
    db.execute("set memory_limit='3GB'")
    db.begin()
    update(db)
    db.commit()
    db.execute(
        "copy backtest_quality_by_symbol to ? (header,format csv)",
        [str(ROOT / "backtest_quality_by_symbol.csv")],
    )
    for query in [
        "select reason,count(*) from close_gap_evidence group by 1 order by 2 desc",
        "select close_status,count(*) from research_day_quality group by 1",
        "select return_status,count(*) from research_day_quality group by 1",
    ]:
        print(db.execute(query).fetchall())
    db.close()
