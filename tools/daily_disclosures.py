"""Collect as-filed SEC facts for newly indexed accessions of tracked issuers."""

import json
import time

import pandas as pd


def collect(db, index, end, cached, errors):
    filings = []
    facts = []
    if index is None:
        return filings, facts
    db.register("incoming_index", index)
    try:
        # Use the frozen mirror's last acceptance as the initial sync watermark.
        # Retain older unresolved accessions in the index across quarters.
        seen = db.execute(
            "select count(*) from information_schema.tables where table_name='daily_sec_facts'"
        ).fetchone()[0]
        floor_sql = "select (max(accepted::timestamp)::date-7)::varchar from sec_mirror_filings"
        if seen:
            floor_sql += " where not exists(select 1 from daily_sec_facts f where f.adsh=sec_mirror_filings.adsh)"
        rows = db.execute(f"""select distinct i.cik,i.edgar_path from (select cik,edgar_path,form_type,filed from incoming_index union all select cik,edgar_path,form_type,filed from edgar_index where filed>=({floor_sql})) i
           where i.cik in (select cik from sec_mirror_filings)
           and i.form_type not like '25%' and i.filed>=
           ({floor_sql})
           and not exists(select 1 from sec_mirror_filings m where
           m.adsh=ltrim(replace(split_part(split_part(i.edgar_path,'/',-1),'.',1),'-',''),'0'))""").fetchall()
    finally:
        db.unregister("incoming_index")
    issuers = {}
    for cik, path in rows:
        issuers.setdefault(cik, set()).add(path.split("/")[-1].split(".")[0])
    for cik, wanted in issuers.items():
        try:
            key = cik.zfill(10)
            sub = json.loads(
                cached(
                    f"SEC/{key}-sub.json", f"https://data.sec.gov/submissions/CIK{key}.json", "sec"
                )
            )
            recent = pd.DataFrame(sub["filings"]["recent"])
            recent = recent[recent.accessionNumber.isin(wanted)]
            if recent.empty:
                raise ValueError("近期申报未匹配")
            time.sleep(0.15)
            doc = json.loads(
                cached(
                    f"SEC/{key}-facts.json",
                    f"https://data.sec.gov/api/xbrl/companyfacts/CIK{key}.json",
                    "sec",
                )
            )
            if int(doc["cik"]) != int(cik):
                raise ValueError("CIK 不匹配")
            ticker = db.execute(
                "select ticker from sec_mirror_filings where cik=? order by accepted desc limit 1",
                [cik],
            ).fetchall()[0][0]
            matched = set()
            for ns, tags in doc["facts"].items():
                for tag, item in tags.items():
                    for unit, records in item["units"].items():
                        for r in records:
                            if r["accn"] in wanted:
                                matched.add(r["accn"])
                                facts.append(
                                    (
                                        str(int(r["accn"].replace("-", ""))),
                                        ns,
                                        tag,
                                        unit,
                                        r.get("start"),
                                        r["end"],
                                        str(r["val"]),
                                    )
                                )
            for r in recent.itertuples():
                if r.accessionNumber not in matched:
                    errors["SEC/" + r.accessionNumber] = "尚无结构化数值"
                    continue
                accepted = (
                    pd.Timestamp(r.acceptanceDateTime)
                    .tz_convert("America/New_York")
                    .strftime("%Y-%m-%d %H:%M:%S")
                )
                filings.append(
                    (
                        str(int(r.accessionNumber.replace("-", ""))),
                        cik,
                        str(sub.get("sic", "")),
                        r.form,
                        r.reportDate,
                        accepted,
                        None,
                        None,
                        str(r.form.endswith("/A")),
                        ticker,
                    )
                )
        except Exception as e:
            errors["SEC/" + cik] = str(e)
    return filings, facts
