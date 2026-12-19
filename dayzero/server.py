"""Loopback review API. Hosted traffic comes through the authenticated TLS proxy."""

import json
import os
import secrets
import sqlite3
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import unquote

from pydantic import ValidationError

from dayzero.archive import MAX_ARCHIVE, Imports, storage
from dayzero.finance import Drill, Finance, Review
from dayzero.guide import Guide, Question
from dayzero.providers.router import Router
from dayzero.review import current_review
from dayzero.skills.intake_quarantine import MAX_BYTES
from dayzero.uploads import read_bill


def review_server(port, output, invoices, router, orders=None, *, home=None):
    # Serialize PyMuPDF and provider budget updates. Only summaries live for this session.
    lock = Lock()
    finance = Finance(output) if (output / "audit.json").exists() else None
    imports = Imports(home or output.parent, orders)
    public = os.environ.get("DAYZERO_ORIGIN")
    proxy_token = os.environ.get("DAYZERO_PROXY_TOKEN")
    if public and (not public.startswith("https://") or not proxy_token or len(proxy_token) < 32):
        raise ValueError("Hosted mode requires an HTTPS origin and a proxy secret")
    uploads = []
    cloud = router.textract is not None
    spent = router.spent
    guide = Guide() if router.guide_enabled else None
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

        def authorize(self):
            self.identity = None
            self.origin = public or f"http://127.0.0.1:{self.server.server_port}"
            if self.headers.get_all("Host") != [self.origin.split("//", 1)[1]]:
                return False
            if public:
                token = self.headers.get("X-Dayzero-Proxy", "")
                if not token.isascii() or not secrets.compare_digest(token, proxy_token):
                    return False
                self.identity = self.headers.get("X-Dayzero-User")
                if self.identity not in {"reviewer", "controller"}:
                    return False
            return True

        def sales(self):
            book = imports.book
            selected = self.headers.get("X-Cutoff", "")
            orders, ledger = book.views.get(selected, (None, None))
            if self.path.startswith("/api/orders"):
                expected = self.headers.get("X-Archive")
                if (selected and not orders) or (
                    expected and (not orders or expected != orders.summary["archive_sha256"])
                ):
                    raise ValueError("The sales source changed. Reload the page.")
            return orders, ledger, list(book.views)

        def do_GET(self):
            if not self.authorize():
                return self.reply(403, {})
            if self.path == "/":
                return self.reply(200, current_review(output, unified=bool(imports.book.views)))
            if self.path == "/api/archive":
                return self.reply(200, imports.status)
            try:
                orders, order_finance, views = self.sales()
            except ValueError as exc:
                return self.reply(409, {"error": str(exc)})
            ledger = {"/api/finance": finance, "/api/orders/finance": order_finance}.get(self.path)
            if ledger:
                with lock:
                    activity = session_activity()
                return self.reply(
                    200,
                    {
                        **ledger.state(),
                        "identity": self.identity,
                        "orders": orders is not None,
                        "activity": activity,
                        "guide": guide is not None,
                    },
                )
            if self.path == "/api/orders/summary" and orders:
                return self.reply(
                    200, {"summary": orders.summary, "daily": orders.daily, "views": views}
                )
            path, _, query = self.path.partition("?")
            if path == "/api/orders" and orders:
                try:
                    with lock:
                        reviews = order_finance.state()["reviews"]
                        result = orders.query(query, reviews)
                except KeyError:
                    return self.reply(404, {"error": "Order not found."})
                except ValueError:
                    return self.reply(400, {"error": "Invalid order filters."})
                return self.reply(200, result)
            if self.path == "/api/uploads":
                return self.reply(
                    200,
                    {
                        "uploads": uploads.copy(),
                        "aws": cloud,
                        "guide": guide is not None,
                        "identity": self.identity,
                    },
                )
            self.reply(404, {})

        def do_POST(self):
            nonlocal spent, questions, upload_attempts, upload_tokens, upload_cost, upload_reserved
            if not self.authorize() or self.headers.get_all("Origin") != [self.origin]:
                return self.reply(403, {"error": "Use the authenticated review page."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if self.path == "/api/archive":
                if self.identity == "controller":
                    return self.reply(403, {"error": "Use the reviewer account to import data."})
                if self.headers.get("Content-Type") not in {
                    "application/zip",
                    "application/octet-stream",
                }:
                    return self.reply(415, {"error": "Upload one ZIP archive."})
                if self.headers.get("Transfer-Encoding") or not 0 < size <= MAX_ARCHIVE:
                    return self.reply(413, {"error": "Choose a non-empty ZIP up to 256 MiB."})
                name = unquote(self.headers.get("X-Filename", ""))
                if (
                    not name.lower().endswith(".zip")
                    or not name.isprintable()
                    or len(name) > 180
                    or "/" in name
                    or "\\" in name
                ):
                    return self.reply(400, {"error": "Choose a ZIP file."})
                try:
                    self.connection.settimeout(120)
                    if "X-Part" in self.headers:
                        try:
                            index = int(self.headers["X-Part"])
                            total = int(self.headers.get("X-Archive-Size", ""))
                        except ValueError:
                            return self.reply(400, {"error": "Invalid archive size or part."})
                        state = imports.receive_part(
                            self.rfile,
                            size,
                            name,
                            self.headers.get("X-Archive-SHA256", ""),
                            index,
                            total,
                        )
                        return self.reply(202, state)
                    imports.receive(self.rfile, size, name)
                except ValueError as exc:
                    return self.reply(409, {"error": str(exc)})
                except OSError:
                    return self.reply(503, {"error": "Upload interrupted. Retry the ZIP."})
                return self.reply(202, imports.status)
            try:
                orders, order_finance, _ = self.sales()
            except ValueError as exc:
                return self.reply(409, {"error": str(exc)})
            model = {
                "/api/reviews": Review if finance else None,
                "/api/orders/reviews": Review if order_finance else None,
                "/api/drills": Drill if finance else None,
                "/api/guide": Question if guide else None,
            }.get(self.path)
            if model:
                if self.headers.get("Content-Type") != "application/json":
                    return self.reply(415, {"error": "JSON required."})
                limit = 256 * 1024 if model is Review else 4096
                if self.headers.get("Transfer-Encoding") or not 0 < size <= limit:
                    return self.reply(413, {"error": "Invalid request size."})
                try:
                    raw = self.rfile.read(size)
                    if len(raw) != size:
                        return self.reply(400, {"error": "Incomplete request."})
                    request = model.model_validate_json(raw)
                    if self.identity and model is Review:
                        if (request.action == "sign") != (self.identity == "controller"):
                            return self.reply(
                                403,
                                {
                                    "error": "Only the independent controller can sign. Use the reviewer account for dispositions."
                                },
                            )
                        request = request.model_copy(update={"reviewer": self.identity})
                    with lock:
                        if model is Question:
                            if request.workspace == "orders" and not orders:
                                raise ValueError("No sales snapshot loaded.")
                            questions += 1
                            result, cost = guide.select(
                                request.query, router.limit - spent, workspace=request.workspace
                            )
                            spent += cost
                        else:
                            ledger = (
                                order_finance if self.path == "/api/orders/reviews" else finance
                            )
                            result = ledger.submit(request)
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
                return self.reply(403, {"error": "Use the authenticated review page."})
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
                    company = unquote(self.headers.get("X-Company", "")) or None
                    result = read_bill(raw, name, invoices, worker, output=output, company=company)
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
    with review_server(port, output, invoices, router, orders, home=storage()) as server:
        print(
            f"Day Zero close at http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
