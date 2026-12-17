"""Stdlib HTTP JSON API server for WhyGuard."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from wg.adapter import BackendUnavailableError, MemoryBackend, get_backend
from wg.core import (
    EXIT_CONFLICT,
    EXIT_NO_RATIONALE,
    _is_stale,
    check_change,
    check_diff_for_file,
    detect_conflicts,
    ingest_rationales,
    reevaluate_rationale,
    validate_rationales_payload,
    why_rationale,
)
from wg.schema import ValidationError

_INDEX_HTML_PATH = Path(__file__).resolve().parent / "index.html"
_SAMPLE_RATIONALES_PATH = Path(__file__).resolve().parent.parent / "sample_input" / "rationales.json"


def _load_sample_rationales() -> list[dict[str, Any]]:
    if not _SAMPLE_RATIONALES_PATH.exists():
        return []
    try:
        data = json.loads(_SAMPLE_RATIONALES_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("rationales"), list):
            return data["rationales"]
        if isinstance(data, list):
            return data
    except (OSError, json.JSONDecodeError):
        return []
    return []


class WhyGuardHTTPServer(ThreadingHTTPServer):
    """Threading HTTP server carrying WhyGuard backend configuration."""

    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        backend_choice: str | None = None,
        store_path: Path | None = None,
        quiet: bool = False,
    ) -> None:
        self.backend_choice = backend_choice
        self.store_path = store_path
        self.quiet = quiet
        super().__init__(server_address, WhyGuardRequestHandler)

    def resolve_backend(self) -> MemoryBackend:
        return get_backend(
            backend_choice=self.backend_choice,
            store_path=self.store_path,
            stderr=sys.stderr,
        )


class WhyGuardRequestHandler(BaseHTTPRequestHandler):
    """JSON request handler for WhyGuard endpoints."""

    server: WhyGuardHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        if not self.server.quiet:
            super().log_message(format, *args)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, content: str) -> None:
        body = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _render_dashboard(self, backend: MemoryBackend) -> str:
        items: list[dict[str, Any]] = []
        if hasattr(backend, "list_all"):
            items = backend.list_all()  # type: ignore[attr-defined]
        else:
            items = backend.recall(query="rationale", tags=["type:rationale"])

        conflicts = detect_conflicts(items)
        bootstrap = {
            "backend": backend.name,
            "items": [
                {
                    "id": str((it.get("metadata") or {}).get("id") or it.get("id") or ""),
                    "metadata": it.get("metadata") or {},
                    "tags": it.get("tags") or [],
                    "stale": _is_stale([it]),
                }
                for it in items
            ],
            "conflicts": conflicts,
            "sampleRationales": _load_sample_rationales(),
        }
        payload_json = json.dumps(bootstrap, ensure_ascii=False).replace("</", "<\\/")
        script_tag = f'<script id="whyguard-bootstrap" type="application/json">{payload_json}</script>'
        template = _INDEX_HTML_PATH.read_text(encoding="utf-8")
        return template.replace("<!--WHYGUARD_INITIAL_DATA-->", script_tag, 1)

    def _read_json_body(self) -> Any:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            raise ValidationError("request body is required")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValidationError("invalid Content-Length header") from exc
        if length <= 0:
            raise ValidationError("request body is empty")

        raw_bytes = self.rfile.read(length)
        try:
            return json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError(f"invalid JSON request body: {exc}") from exc

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            try:
                backend = self.server.resolve_backend()
                self._send_html(200, self._render_dashboard(backend))
            except (BackendUnavailableError, RuntimeError) as exc:
                self._send_json(503, {"status": "unavailable", "error": str(exc)})
            return

        if parsed.path == "/health":
            try:
                backend = self.server.resolve_backend()
                self._send_json(200, {"status": "ok", "backend": backend.name})
            except (BackendUnavailableError, RuntimeError) as exc:
                self._send_json(503, {"status": "unavailable", "error": str(exc)})
            return

        if parsed.path == "/why":
            params = parse_qs(parsed.query)
            file_arg = (params.get("file") or [""])[0]
            try:
                backend = self.server.resolve_backend()
                payload, code = why_rationale(backend, file_arg)
                if code == EXIT_NO_RATIONALE:
                    self._send_json(404, payload)
                elif code == EXIT_CONFLICT:
                    self._send_json(409, payload)
                else:
                    self._send_json(200, payload)
            except ValidationError as exc:
                self._send_json(400, {"error": str(exc)})
            except (BackendUnavailableError, RuntimeError) as exc:
                self._send_json(503, {"error": str(exc)})
            return

        self._send_json(404, {"error": "not found", "path": parsed.path})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path not in ("/ingest", "/check", "/reevaluate"):
            self._send_json(404, {"error": "not found", "path": parsed.path})
            return

        try:
            body = self._read_json_body()
            backend = self.server.resolve_backend()

            if parsed.path == "/ingest":
                rationales = validate_rationales_payload(body)
                payload = ingest_rationales(backend, rationales)
                self._send_json(200, payload)
                return

            if not isinstance(body, dict):
                raise ValidationError("JSON body must be an object")

            if parsed.path == "/check":
                file_path = body.get("file")
                if not isinstance(file_path, str):
                    raise ValidationError("field 'file' is required")

                if isinstance(body.get("diff"), str):
                    payload, code = check_diff_for_file(backend, file_path, body["diff"])
                elif isinstance(body.get("change"), str):
                    payload, code = check_change(backend, file_path, body["change"])
                else:
                    raise ValidationError("field 'change' or 'diff' is required")

                status = 404 if code == EXIT_NO_RATIONALE else 200
                self._send_json(status, payload)
                return

            if parsed.path == "/reevaluate":
                file_path = body.get("file")
                fact = body.get("fact")
                if not isinstance(file_path, str) or not isinstance(fact, str):
                    raise ValidationError("fields 'file' and 'fact' are required")
                payload, code = reevaluate_rationale(backend, file_path, fact)
                status = 404 if code == EXIT_NO_RATIONALE else 200
                self._send_json(status, payload)
                return

        except ValidationError as exc:
            self._send_json(400, {"error": str(exc)})
        except (BackendUnavailableError, RuntimeError) as exc:
            self._send_json(503, {"error": str(exc)})


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    backend_choice: str | None = None,
    store_path: Path | None = None,
    quiet: bool = False,
) -> WhyGuardHTTPServer:
    """Create a configured WhyGuard HTTP server instance."""
    return WhyGuardHTTPServer(
        server_address=(host, port),
        backend_choice=backend_choice,
        store_path=store_path,
        quiet=quiet,
    )
