#!/usr/bin/env python3
"""Serve a loopback-only working preview of a genealogy project's private data over allowlisted routes; not cleared for publication."""

from __future__ import annotations

import argparse
import mimetypes
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


RASTER_SIGNATURES = {
    ".gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
    ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
    ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    ".webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
}


def _read_raster_header(path: Path) -> bytes:
    """Read only the bytes needed for raster signature verification."""
    with path.open("rb") as raster_file:
        return raster_file.read(32)


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _safe_file(root: Path, relative: Path, *, raster: bool = False) -> Path | None:
    candidate = root.joinpath(*relative.parts)
    try:
        unresolved = root
        for part in relative.parts:
            unresolved = unresolved / part
            if unresolved.is_symlink():
                return None
        resolved = candidate.resolve(strict=True)
        if not _inside(resolved, root) or not resolved.is_file():
            return None
        if raster:
            verifier = RASTER_SIGNATURES.get(resolved.suffix.casefold())
            if verifier is None or not verifier(_read_raster_header(resolved)):
                return None
        return resolved
    except (OSError, ValueError):
        return None


def _route(root: Path, request_target: str) -> Path | None:
    try:
        parsed = urlsplit(request_target)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            return None
        decoded = unquote(parsed.path, errors="strict")
        if unquote(decoded, errors="strict") != decoded:
            return None
    except (UnicodeError, ValueError):
        return None
    if "\x00" in decoded or "\\" in decoded:
        return None
    if decoded == "/":
        return _safe_file(root, Path("static/index.html"))
    if decoded == "/data/tree.json":
        return _safe_file(root, Path("data/tree.json"))
    if not decoded.startswith("/img/"):
        return None
    parts = decoded.removeprefix("/img/").split("/")
    if not parts or any(not part or part in {".", ".."} or part.startswith(".") for part in parts):
        return None
    return _safe_file(root, Path("img", *parts), raster=True)


class ArchiveRequestHandler(BaseHTTPRequestHandler):
    """Small, fail-closed handler bound to one project root."""

    server_version = "GenealogyPreview"
    sys_version = ""

    def __init__(self, *args, project_root: Path, **kwargs):
        self.project_root = project_root.resolve(strict=True)
        super().__init__(*args, **kwargs)

    def end_headers(self) -> None:
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _has_expected_host(self) -> bool:
        expected = f"127.0.0.1:{self.server.server_address[1]}"
        return self.headers.get_all("Host", []) == [expected]

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler interface
        if not self._has_expected_host():
            self.send_response(HTTPStatus.BAD_REQUEST)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        target = _route(self.project_root, self.path)
        if target is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            body = target.read_bytes()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.name == "tree.json":
            content_type = "application/json"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8" if content_type.startswith(("text/", "application/json")) else content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        return


def make_handler(project_root: Path):
    """Bind the handler to a root without changing process-wide working directory."""
    return partial(ArchiveRequestHandler, project_root=Path(project_root))


def make_server(
    project_root: Path, host: str = "127.0.0.1", port: int = 8000
) -> ThreadingHTTPServer:
    """Create a threaded local preview server; callers own shutdown and close."""
    if host != "127.0.0.1":
        raise ValueError("Preview host must be literal 127.0.0.1.")
    if not 0 <= port <= 65535:
        raise ValueError("Preview port must be between 0 and 65535.")
    if port == 80:
        raise ValueError("Preview port 80 is unsupported because browsers omit its Host port.")
    return ThreadingHTTPServer((host, port), make_handler(Path(project_root)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="bind port (default: 8000)")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        server = make_server(root, port=args.port)
    except (OSError, OverflowError, ValueError) as error:
        parser.error(str(error))
    print(
        f"Working preview of private data at http://127.0.0.1:{server.server_address[1]} "
        "(loopback only). Not cleared for publication.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
