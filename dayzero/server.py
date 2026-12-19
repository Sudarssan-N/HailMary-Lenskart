"""Loopback-only review server. Uploads never enter a batch or become payable."""

import json
import sqlite3
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import unquote

from pydantic import ValidationError

from dayzero.finance import Drill, Finance, Review
from dayzero.guide import Guide, Question
from dayzero.providers.router import Router
from dayzero.review import current_review
from dayzero.skills.intake_quarantine import MAX_BYTES
from dayzero.uploads import read_bill


def review_server(port, output, invoices, router, orders=None):
    # Serialize PyMuPDF and provider budget updates. Only summaries live for this session.
    lock = Lock()
    sales = orders is not None and invoices is None
    finance = (
        Finance(output, orders if sales else None)
        if sales or (output / "audit.json").exists()
        else None
    )
    uploads = []
    cloud = router.textract is not None
    spent = router.spent
    guide = Guide() if cloud else None
    # Count attempts, including repeat uploads and partial failures, without retaining input.
    upload_cost = upload_reserved = Decimal(0)
    upload_tokens = upload_attempts = questions = 0

    def session_activity():
        chat = guide.router if guide else None
        reserved = upload_reserved + (chat.reserved if chat else 0)
        return {
            "uploads": upload_attempts,
            "cloud_questions": questions,
            "tokens": upload_tokens + (chat.tokens if chat else 0),
            "estimated_usd": float(upload_cost + (chat.spent if chat else 0) - reserved),
            "reserved_usd": float(reserved),
        }

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def log_message(self, *args):
            pass  # No file names, headers, or SDK details in request logs.

        def reply(self, code, body):
            html = isinstance(body, bytes)
            raw = body if html else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header(
                "Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8"
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()
            self.wfile.write(raw)

        def local(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.local():
                return self.reply(403, {})
            if self.path == "/":
                if sales:
                    from dayzero.review import sales_review

                    return self.reply(200, sales_review())
                return self.reply(200, current_review(output))
            if self.path == "/api/finance" and finance:
                with lock:
                    activity = session_activity()
                return self.reply(
                    200, {**finance.state(), "orders": orders is not None, "activity": activity}
                )
            if self.path == "/api/orders/summary" and orders:
                return self.reply(200, {"summary": orders.summary, "daily": orders.daily})
            path, _, query = self.path.partition("?")
            if path == "/api/orders" and orders:
                try:
                    with lock:
                        reviews = finance.state()["reviews"] if sales else ()
                        result = orders.query(query, reviews)
                except KeyError:
                    return self.reply(404, {"error": "Order not found."})
                except ValueError:
                    return self.reply(400, {"error": "Invalid order filters."})
                return self.reply(200, result)
            if self.path == "/api/uploads" and not sales:
                return self.reply(
                    200, {"uploads": uploads.copy(), "aws": cloud, "guide": guide is not None}
                )
            self.reply(404, {})

        def do_POST(self):
            nonlocal spent, questions, upload_attempts, upload_tokens, upload_cost, upload_reserved
            if not self.local() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
                return self.reply(403, {"error": "Use the local review page."})
            if sales and self.path != "/api/reviews":
                return self.reply(404, {})
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            model = {
                "/api/reviews": Review if finance else None,
                "/api/drills": Drill if finance else None,
                "/api/guide": Question if guide else None,
            }.get(self.path)
            if model:
                if self.headers.get("Content-Type") != "application/json":
                    return self.reply(415, {"error": "JSON required."})
                if self.headers.get("Transfer-Encoding") or not 0 < size <= 4096:
                    return self.reply(413, {"error": "Invalid request size."})
                try:
                    raw = self.rfile.read(size)
                    if len(raw) != size:
                        return self.reply(400, {"error": "Incomplete request."})
                    request = model.model_validate_json(raw)
                    with lock:
                        if model is Question:
                            questions += 1
                            result, cost = guide.select(request.query, router.limit - spent)
                            spent += cost
                        else:
                            result = finance.submit(request)
                except ValidationError:
                    return self.reply(400, {"error": "Check the submitted fields."})
                except ValueError as exc:
                    return self.reply(409, {"error": str(exc)})
                except sqlite3.Error:
                    return self.reply(503, {"error": "Batch unavailable. Check the local files."})
                return self.reply(200, result)
            if (
                self.path != "/api/uploads"
                or self.headers.get("Content-Type") != "application/octet-stream"
            ):
                return self.reply(403, {"error": "Use the local review page."})
            if self.headers.get("Transfer-Encoding") or not 0 < size <= MAX_BYTES:
                return self.reply(413, {"error": "Choose a non-empty bill up to 8 MiB."})
            name = unquote(self.headers.get("X-Filename", ""))[:180]
            if not name.isprintable() or not name or "/" in name or "\\" in name:
                return self.reply(400, {"error": "Choose a valid file name."})
            use_aws = self.headers.get("X-Processing") == "aws"
            if use_aws and not cloud:
                return self.reply(400, {"error": "Start with --serve --aws to enable AWS."})
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.reply(400, {"error": "Incomplete upload. Try again."})
            with lock:
                # Reopen SDK clients so a refreshed MFA session works without restarting.
                try:
                    worker = Router.aws_only() if use_aws else Router()
                except ValueError:
                    return self.reply(
                        503, {"error": "Check the AWS profile or select local processing."}
                    )
                if use_aws:
                    worker.limit = router.limit
                    worker.spent = spent
                try:
                    upload_attempts += 1
                    result = read_bill(raw, name, invoices, worker)
                except Exception:  # noqa: BLE001 - never return parser or SDK details
                    return self.reply(
                        422,
                        {
                            "error": "Could not read this bill. Use an unlocked PDF (up to 8 pages), PNG or JPEG. Check scan quality and OCR availability."
                        },
                    )
                finally:
                    if use_aws:
                        upload_cost += worker.spent - spent
                        upload_tokens += worker.tokens
                        upload_reserved += worker.reserved
                        spent = worker.spent
                uploads[:] = [result, *(u for u in uploads if u["id"] != result["id"])][:100]
            self.reply(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port, output, invoices, router, orders=None):
    with review_server(port, output, invoices, router, orders) as server:
        print(
            f"Review invoices at http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
