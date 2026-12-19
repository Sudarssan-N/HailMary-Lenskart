"""Read the source archive without extracting paths or importing customer columns into reports."""

import csv
import re
import stat
import tempfile
import zipfile
from collections import defaultdict
from decimal import Decimal


def table(path):
    bucket, name, *_ = path.split("/")
    if bucket == "sales_report":
        return "sales"
    if bucket == "cogs":
        return "costs" if "barcode_level" in path else "cost_rollup"
    if bucket == "insurance":
        return (
            "ins_orders"
            if name.startswith("insurance_orders")
            else "ins_cd"
            if name.startswith("cd_report")
            else "ins_rules"
        )
    if bucket == "pg" and name == "cred" and "refund" in path.lower():
        return "pg_cred_events"
    if bucket == "cod" and name == "bluedart" and "summary" in path:
        return "cod_summary"
    if bucket == "cms_pos":
        return {
            "cash_reco_franchise_day": "cash_day",
            "cash_reco_order_lines": "cash_lines",
            "wallet_transaction_report": "wallet",
            "missing_credit_upload": "manual",
            "cms_orders": "pickup",
        }[name]
    result = bucket + "_" + name.removesuffix(".csv")
    if not re.fullmatch("[a-z_]+", result):
        raise ValueError("Unexpected feed " + path)
    return result


def paise(s):
    return int(Decimal(s.replace(",", ".")) * 100)


def parse_bank(text, src):
    text = text.replace("\r", "")
    account = re.search(r":25:([^\n]+)", text)[1]

    def bal(tag):
        m = re.search(tag + r":([CD])\d{6}INR([\d,]+)", text)
        return paise(m[2]) * (1 if m[1] == "C" else -1)

    rows = []
    for n, chunk in enumerate(text.split(":61:")[1:], 1):
        m = re.match(r"(\d{6})\d{4}([CD])R?([\d,]+)N(\w{3})([^/\n]*)", chunk)
        if not m:
            raise ValueError(f"Unrecognized MT940 entry {src} #{n}")
        day = "20" + m[1][:2] + "-" + m[1][2:4] + "-" + m[1][4:]
        desc = chunk.split(":86:", 1)[-1].split(":62")[0].strip().replace("\n", " ")
        rows.append(
            (src, n, account, day, paise(m[3]) * (1 if m[2] == "C" else -1), m[4], m[5], desc)
        )
    opening, closing = bal(":60F"), bal(":62F")
    return rows, (src, account, opening, closing, opening + sum(x[4] for x in rows) - closing)


FEEDS = {
    "cash_day",
    "cash_lines",
    "pickup",
    "manual",
    "wallet",
    "cod_bluedart",
    "cod_summary",
    "cod_delhivery",
    "cod_fsr",
    "cod_partner_rules",
    "cod_shadowfax",
    "cod_velocity",
    "costs",
    "cost_rollup",
    "franchise_franchise_brand_margin",
    "franchise_franchise_master",
    "ins_cd",
    "ins_orders",
    "ins_rules",
    "mdr_bank_holidays",
    "mdr_payment_method_buckets",
    "mdr_pg_commercials",
    "oms_order",
    "oms_payment",
    "oms_refund",
    "pg_cred_events",
    "pg_cred",
    "pg_easebuzz",
    "pg_payu",
    "pg_phonepe",
    "pg_pinelabs",
    "pg_plural",
    "pg_razorpay",
    "pg_razorpay_pos",
    "sales",
}


def validated_members(z):
    items = z.infolist()
    if len(items) > 6000 or sum(i.file_size for i in items) > 2500 * 1024**2:
        raise ValueError("Archive exceeds expanded size or file count limit")
    seen = set()
    for item in items:
        path = re.sub("^lenskart-[^/]+/", "", item.filename)
        if item.is_dir():
            continue
        if (
            not path.isprintable()
            or len(path) > 300
            or "\\" in path
            or set(path.split("/")) & {"", ".", ".."}
            or path in seen
            or stat.S_ISLNK(item.external_attr >> 16)
            or item.flag_bits & 1
            or item.file_size > 32 * 1024**2
            or item.compress_type not in {zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED}
        ):
            raise ValueError("Invalid ZIP entry")
        seen.add(path)
        yield path, item


def ingest(db, archive, output):
    groups = defaultdict(list)
    entries, statements = [], []
    inventory = []
    with zipfile.ZipFile(archive) as z:
        for path, item in validated_members(z):
            if path.lower().endswith(".md"):
                continue
            if path.startswith("bank/"):
                if item.file_size > 2 * 1024**2:
                    raise ValueError("Oversized bank statement")
                text = z.read(item).decode()
                lines, statement = parse_bank(text, path)
                entries.extend(lines)
                closing_date = re.search(r":62F:[CD](\d{6})INR", text)[1]
                statements.append(
                    (*statement, f"20{closing_date[:2]}-{closing_date[2:4]}-{closing_date[4:]}")
                )
                inventory.append((path, "bank", len(lines), item.CRC))
            elif path.endswith(".csv"):
                feed = table(path)
                if feed not in FEEDS:
                    raise ValueError("Unknown feed")
                groups[feed].append((path, item))
            else:
                raise ValueError(f"Unexpected file {path}")
        if groups.keys() != FEEDS or not statements:
            raise ValueError("Missing feeds")
        db.execute(
            "create table bank(src varchar,rn int,account varchar,dt date,amt bigint,kind varchar,ref varchar,narr varchar)"
        )
        db.execute(
            "create table statements(src varchar,account varchar,opening bigint,closing bigint,delta bigint,statement_date date)"
        )
        # One commit for all statement headers and lines. A separate durable
        # write per line dominates import time on a network-backed volume.
        print("Reading bank statements", flush=True)
        db.execute("BEGIN TRANSACTION")
        try:
            db.executemany("insert into bank values (?,?,?,?,?,?,?,?)", entries)
            db.executemany("insert into statements values (?,?,?,?,?,?)", statements)
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
        for name, files in groups.items():
            with tempfile.NamedTemporaryFile(dir=output, suffix=".csv") as out:
                head = None
                for path, info in files:
                    with z.open(info) as f:
                        h = f.readline().decode("utf-8-sig").strip()
                        if head is None:
                            head = h
                            out.write(("src,rn," + head + "\n").encode())
                        elif head != h:
                            raise ValueError("Schema drift: " + path)
                        prefix = ('"' + path.replace('"', '""') + '",').encode()
                        count = 0
                        for n, row in enumerate(f, 2):
                            if not row.strip():
                                continue
                            out.write(prefix + str(n).encode() + b"," + row.rstrip(b"\r\n") + b"\n")
                            count += 1
                        inventory.append((path, name, count, info.CRC))
                out.flush()
                # Input uses one record per physical line. DuckDB rejects malformed records.
                db.execute(
                    f"""create table {name} as select * from read_csv(?,header=true,
                    delim=',',quote='"',escape='"',all_varchar=true,normalize_names=true,
                    auto_detect=true,sample_size=512,parallel=false,strict_mode=true)""",
                    [out.name],
                )
                rows = db.execute(f"select count(*) from {name}").fetchone()[0]
                if rows != sum(r[2] for r in inventory if r[1] == name):
                    raise ValueError("Row count drift " + name)
                print(name, rows, flush=True)
    with (output / "manifest.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "feed", "records", "crc32"])
        writer.writerows(inventory)
