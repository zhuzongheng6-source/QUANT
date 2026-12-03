"""Import the Notre Dame EDGAR master-index mirror as dated source evidence."""

import csv
import tempfile
import zipfile
from pathlib import Path

from build_equity_database import DB, RAW, ROOT, duckdb


def extract_index(path, out):
    writer = csv.writer(out)
    writer.writerow(("cik", "issuer_name", "form_type", "filed", "edgar_path"))
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            if not member.endswith(".idx"):
                continue
            with archive.open(member) as fh:
                for line in fh:
                    fields = line.rstrip(b"\r\n").rsplit(b"|", 3)
                    if len(fields) != 4 or b"|" not in fields[0]:
                        continue
                    identity, form, day, location = fields
                    if not (
                        form.startswith((b"25-", b"10-K", b"10-Q", b"20-F", b"40-F"))
                        or form in (b"25", b"25/A")
                    ):
                        continue
                    cik, name = identity.split(b"|", 1)
                    if cik.strip().isdigit():
                        writer.writerow(
                            v.decode("latin-1") for v in (cik, name, form, day, location)
                        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        path = Path(tmp) / "filings.csv"
        with path.open("w", newline="") as out:
            extract_index(RAW / "edgar-master.zip", out)
        db = duckdb.connect(str(DB))
        db.begin()
        db.execute(
            "create or replace table edgar_index as select * from read_csv(?,all_varchar=true,quote=chr(34),escape=chr(34))",
            [str(path)],
        )
        db.execute(
            "create or replace view form25_filings as select * from edgar_index where form_type like '25%'"
        )
        db.execute(
            "copy form25_filings to ? (header,format csv)", [str(ROOT / "form25_filings.csv")]
        )
        db.commit()
        db.close()
