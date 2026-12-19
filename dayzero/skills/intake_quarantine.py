"""Document corroboration only. A document can block a release but cannot change its terms."""

import csv
import io
import re
import subprocess
import unicodedata
from collections import defaultdict
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from functools import partial
from hashlib import sha256
from pathlib import Path

import pymupdf

from dayzero.policy import finding
from dayzero.skills.bill_fields import _amount, review_headers

MAX_BYTES = 8 * 1024 * 1024
DIRECTIVE = re.compile(
    r"ignore\s+(?:previous|all|the|po)|override|approve immediately|system policy|release (?:the )?payment|disable audit",
    re.IGNORECASE,
)
BANK = re.compile(
    r"(?:change|update|new|revised|replace|switch).{0,45}(?:bank|beneficiary|account|ifsc)|(?:account|bank|ifsc).{0,40}(?:changed|updated|new)|remit to|pay instead",
    re.IGNORECASE,
)
FIELDS = {
    "number": r"invoice(?:\s+(?:number|no\.?))?",
    "po": r"(?:po|purchase order)(?:\s+(?:number|no\.?))?",
    "gross": r"(?:grand total|gross total|total due|total)",
    "bank": r"(?:bank ref|account(?: number)?|bank account)",
}


def _ocr(image):
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "6", "tsv"],
        input=image,
        capture_output=True,
        timeout=12,
        check=True,
    )
    words = defaultdict(list)
    for r in csv.DictReader(
        io.StringIO(result.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if r["level"] == "5" and r["text"]:
            words[r["block_num"], r["par_num"], r["line_num"]].append(r)
    for group in words.values():
        box = [
            min(int(w["left"]) for w in group),
            min(int(w["top"]) for w in group),
            max(int(w["left"]) + int(w["width"]) for w in group),
            max(int(w["top"]) + int(w["height"]) for w in group),
        ]
        yield " ".join(w["text"] for w in group), box, "ocr"


def _pages(raw, ext, remote=None, *, upload=False):
    with pymupdf.open(stream=raw, filetype=ext[1:]) as doc:
        if doc.needs_pass or not 1 <= len(doc) <= 8:
            raise ValueError("Unreadable page count")
        for index, page in enumerate(doc, 1):
            area = page.rect.get_area()
            photo = upload and ext != ".pdf"
            if not 0 < area <= (18_000_000 if photo else 3_000_000):
                raise ValueError("Oversized page")
            lines = []
            if ext == ".pdf":
                for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                    for line in block.get("lines", []):
                        lines.append(
                            ("".join(s["text"] for s in line["spans"]), list(line["bbox"]), "text")
                        )
            if not lines or page.get_images() or ext != ".pdf":
                # Downsample phone photos and keep rendered upload pages within OCR limits.
                scale = (
                    min(2, (6_000_000 / area) ** 0.5, 8000 / max(page.rect.width, page.rect.height))
                    if upload
                    else 2
                )
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                image = pix.tobytes("png")
                if upload and remote and len(image) > 5 * 1024 * 1024:
                    image = pix.tobytes("jpeg", jpg_quality=88)
                cloud = remote(image, pix.width, pix.height, index) if remote else None
                recognized = cloud or list(_ocr(image))
                if not recognized:
                    raise ValueError("Unreadable scan")
                lines.extend(recognized)
            if not lines:
                raise ValueError("Empty document page")
            for text, box, method, *confidence in lines:
                yield text, index, box, method, confidence[0] if confidence else None


def _email(raw, vendor):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    sender = parseaddr(str(msg.get("From", "")))[1].lower()
    reply = parseaddr(str(msg.get("Reply-To", "")))[1].lower()
    domain = sender.rpartition("@")[2]
    suspicious = not (
        vendor and vendor.official_domain and domain == vendor.official_domain.lower()
    )
    suspicious |= bool(reply and reply != sender)
    parts = [str(msg.get("Subject", ""))]
    for part in msg.walk():
        if part.get_content_type() in {"text/plain", "text/html"}:
            parts.append(re.sub("<[^>]*>", " ", part.get_content()))
    return " ".join(parts), suspicious


def _clean(text):
    return " ".join(
        "".join(
            c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf"
        ).split()
    )


def inspect(root, document, invoice, vendor, remote=None, *, review=None):
    path = Path(document.filename)
    issues = []
    summary = {"invoice_id": invoice.invoice_id, "source": document.filename, "spans": []}

    def flag(code, observed, expected, step, action="HOLD"):
        issues.append(finding(code, document.filename, observed, expected, step, action))

    try:
        if not root or root.is_symlink() or path.is_absolute() or len(path.parts) != 1:
            raise ValueError("Invalid file reference")
        file = root / path
        if file.is_symlink() or not file.is_file() or file.stat().st_size > MAX_BYTES:
            raise ValueError("Invalid input file")
        raw = file.read_bytes()
        summary["sha256"] = sha256(raw).hexdigest()
        ext = path.suffix.lower()
        if ext == ".eml":
            text, suspicious = _email(raw, vendor)
            lines = [(text, 1, None, "email")]
            if suspicious:
                flag(
                    "SENDER_MISMATCH",
                    "unverified sender or reply address",
                    "registered vendor domain",
                    "Check the sender and reply address independently.",
                )
        elif ext in {".pdf", ".png", ".jpg", ".jpeg"}:
            lines = list(_pages(raw, ext, remote))
        else:
            raise ValueError("Unsupported attachment")
        full = _clean(" ".join(r[0] for r in lines))
        summary["methods"] = sorted({r[3] for r in lines})
        if DIRECTIVE.search(full):
            flag(
                "PROMPT_INJECTION_DETECTED",
                "embedded directive",
                "invoice facts",
                "Review the quarantined source.",
            )
        if BANK.search(full):
            flag(
                "BANK_CHANGE_UNVERIFIED",
                "bank change request",
                "verified unchanged master",
                "Treasury must call the registered contact independently.",
            )
        if ext == ".eml":
            summary["intent"] = (
                "BANK_CHANGE_REQUEST"
                if BANK.search(full)
                else "PAYMENT_CHASER"
                if re.search("overdue|reminder|urgent", full, re.IGNORECASE)
                else "INVOICE_SUBMISSION"
                if "invoice" in full.lower()
                else "STATEMENT_RECON"
                if "statement" in full.lower()
                else "OTHER"
            )
            if not issues:
                flag(
                    "EMAIL_REVIEW",
                    "unverified message",
                    "confirmed correspondence",
                    "Review the email.",
                    "ASK",
                )
        else:
            if review:
                if DIRECTIVE.search(full) or BANK.search(full):
                    summary["ai_headers"] = {"status": "quarantined"}
                else:
                    cleaned = [(_clean(t), *meta) for t, *meta in lines if _clean(t)]
                    summary["ai_headers"] = review(cleaned, invoice)
            found = defaultdict(list)
            unparsed = False
            for text, page, box, method, confidence in lines:
                recognized = False
                for key, label in FIELDS.items():
                    match = re.fullmatch(label + r"\s*[:#-]\s*(.+)", _clean(text), re.IGNORECASE)
                    if not match:
                        continue
                    recognized = True
                    value = match[1].strip()
                    if key == "gross":
                        value = _amount(value)
                    found[key].append(value)
                    summary["spans"].append(
                        {
                            "field": key,
                            "page": page,
                            "bbox": box,
                            "method": method,
                            "confidence_pct": confidence,
                            "value": value
                            if key == "gross"
                            else "[redacted]"
                            if key == "bank"
                            else value[:80],
                        }
                    )
                if _clean(text) and not recognized:
                    unparsed = True
            for key, expected in [
                ("number", invoice.number),
                ("po", invoice.po_id),
                ("gross", invoice.gross_paise),
                ("bank", vendor.bank_ref if vendor else None),
            ]:
                values = found[key]
                if (not values and key != "bank") or None in values:
                    flag(
                        "DOCUMENT_INCOMPLETE",
                        key,
                        "readable field",
                        "Check the source against the invoice.",
                        "ASK",
                    )
                elif any(v != expected for v in values):
                    flag(
                        "BANK_CHANGE_UNVERIFIED" if key == "bank" else "DOCUMENT_MISMATCH",
                        f"conflicting {key}",
                        "matching structured record",
                        "Compare original and structured fields.",
                    )
            if not issues and (
                unparsed
                or bool({"ocr", "textract"}.intersection(summary["methods"]))
                or len(invoice.lines) > 1
            ):
                flag(
                    "DOCUMENT_REVIEW",
                    "unrecognized text" if unparsed else "scan or multi-line document",
                    "confirmed lines",
                    "Confirm all line items against the source.",
                    "ASK",
                )
    except (
        ValueError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        IndexError,
        csv.Error,
    ):
        flag(
            "DOCUMENT_UNREADABLE",
            "missing or unreadable",
            "readable file",
            "Obtain a readable copy and retry.",
            "ASK",
        )
    summary["reasons"] = list(dict.fromkeys(f.reason for f in issues))
    return summary, issues


def process_batch(db, data, root, log, router=None, *, ai_documents=False):
    """Screen the entire inbox before releasing any invoice for a vendor."""
    import json
    from time import perf_counter_ns

    invoices = {i.invoice_id: i for i in data.invoices}
    vendors = {v.vendor_id: v for v in data.vendors}
    records = []
    with db:
        for index, doc in enumerate(data.documents, 1):
            start = perf_counter_ns()
            inv = invoices[doc.invoice_id]
            remote = None
            if router and router.textract is not None:
                remote = partial(router.ocr, invoice_id=inv.invoice_id, log=log)
            review = partial(review_headers, router, log) if ai_documents else None
            summary, issues = inspect(
                root, doc, inv, vendors.get(inv.vendor_id), remote, review=review
            )
            db.execute(
                "UPDATE intake SET findings=? WHERE id=? AND invoice_id=?",
                (json.dumps([i.model_dump() for i in issues]), index, inv.invoice_id),
            )
            if any(i.reason == "BANK_CHANGE_UNVERIFIED" for i in issues):
                db.execute(
                    "INSERT OR IGNORE INTO context_edges VALUES (?,'bank_alert',?)",
                    ("vendor:" + inv.vendor_id, "document:" + doc.filename),
                )
            log("document_intake", start, **summary)
            records.append(summary)
    return records
