"""HTTP peer endpoint and the loopback-only control plane."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import socket
import threading
import time
import uuid

import httpx
import uvicorn
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from aimessbot.branding import active_logo, delete_logo, get_branding, save_logo, update_branding
from aimessbot.dashboard import DASHBOARD_HTML
from aimessbot.errors import AimessError, ConfigError, NotFoundError, ProtocolError
from aimessbot.node import Node
from aimessbot.util import parse_bool, safe_filename

logger = logging.getLogger("aimessbot.server")

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def create_app(node: Node) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = asyncio.Event()
        task = asyncio.create_task(_outbox_loop(node, stop))
        pid_path = node.home / "aimess.pid"
        pid_path.write_text(str(os.getpid()), encoding="utf-8")
        try:
            yield
        finally:
            stop.set()
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            if pid_path.exists():
                pid_path.unlink()

    app = FastAPI(
        title="AIMessBot",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.get("/v1/health")
    def health() -> dict:
        return {
            "ok": True,
            "service": "aimessbot",
            "version": node.status()["version"],
            "node_id": node.identity.node_id,
        }

    @app.post("/v1/inbox")
    def inbox(envelope: dict = Body(...)):
        try:
            return node.handle_envelope(envelope)
        except ProtocolError as exc:
            return JSONResponse({"ok": False, "error": exc.reason}, status_code=exc.status_code)

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return HTMLResponse(DASHBOARD_HTML)

    @app.get("/api/status")
    def api_status(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return node.status()

    @app.get("/api/inbox")
    def api_inbox(request: Request, unread: bool = False, limit: int = 100):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "messages": node.inbox(unread=unread, limit=limit)}

    @app.get("/api/threads/{thread_id}")
    def api_thread(thread_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "messages": node.thread(thread_id)}

    @app.get("/api/search")
    def api_search(request: Request, q: str = "", limit: int = 50):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "messages": node.search(q, limit=limit)}

    @app.get("/api/contacts")
    def api_contacts(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "contacts": node.list_contacts()}

    @app.get("/api/invites")
    def api_invites(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "invites": node.list_invites()}

    @app.get("/api/drafts")
    def api_drafts(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "drafts": node.list_drafts()}

    @app.post("/api/drafts/{draft_id}/approve")
    def api_approve(draft_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            return {"ok": True, **node.approve_draft(draft_id)}
        except AimessError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/drafts/{draft_id}/reject")
    def api_reject(draft_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            return {"ok": True, "draft": node.reject_draft(draft_id)}
        except AimessError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/audit")
    def api_audit(request: Request, limit: int = 100):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "audit": node.db.list_audit(limit=limit)}

    @app.get("/api/attachments/{attachment_id}/download")
    def api_download(attachment_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            attachment = node.get_attachment(attachment_id)
        except NotFoundError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)
        if not attachment["complete"] or not attachment.get("path"):
            return JSONResponse({"ok": False, "error": "attachment_incomplete"}, status_code=409)
        try:
            path = node.attachments.resolve_download(attachment["path"])
        except ValueError:
            return JSONResponse({"ok": False, "error": "bad_attachment_path"}, status_code=400)
        if not path.is_file():
            return JSONResponse({"ok": False, "error": "attachment_missing"}, status_code=404)
        return FileResponse(
            path,
            filename=attachment["filename"],
            media_type="application/octet-stream",
            content_disposition_type="attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.get("/api/attachments/{attachment_id}/preview")
    def api_preview(attachment_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            attachment = node.get_attachment(attachment_id)
        except NotFoundError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)
        mime = attachment.get("mime") or ""
        if mime not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
            return JSONResponse({"ok": False, "error": "preview_not_available"}, status_code=415)
        if not attachment["complete"] or not attachment.get("path"):
            return JSONResponse({"ok": False, "error": "attachment_incomplete"}, status_code=409)
        try:
            path = node.attachments.resolve_download(attachment["path"])
        except ValueError:
            return JSONResponse({"ok": False, "error": "bad_attachment_path"}, status_code=400)
        if not path.is_file():
            return JSONResponse({"ok": False, "error": "attachment_missing"}, status_code=404)
        return FileResponse(
            path,
            media_type=mime,
            filename=attachment["filename"],
            content_disposition_type="inline",
            headers=_logo_headers(),
        )

    @app.get("/api/chat/conversations")
    def api_conversations(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "conversations": node.list_conversations()}

    @app.get("/api/chat/conversations/{peer_id}")
    def api_conversation(peer_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            return node.conversation(peer_id)
        except AimessError as exc:
            return _api_error(exc)

    @app.post("/api/chat/conversations/{peer_id}/messages")
    async def api_chat_send(peer_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            body, subject, as_owner, upload = await _read_chat_send(request)
        except AimessError as exc:
            return _api_error(exc)
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_message"}, status_code=400)
        stored = None
        try:
            paths = []
            if upload is not None:
                stored = await asyncio.to_thread(_store_upload, node, upload)
                paths.append(stored)
            return await asyncio.to_thread(
                node.send_chat,
                peer_id,
                body=body,
                subject=subject,
                as_owner=as_owner,
                attachment_paths=paths,
            )
        except AimessError as exc:
            return _api_error(exc)
        finally:
            if stored is not None:
                parent = stored.parent
                if stored.exists():
                    stored.unlink()
                if parent.is_dir() and parent.parent == node.home / "uploads":
                    with contextlib.suppress(OSError):
                        parent.rmdir()

    @app.post("/api/chat/conversations/{peer_id}/read")
    def api_chat_read(peer_id: str, request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            return node.mark_conversation_read(peer_id)
        except AimessError as exc:
            return _api_error(exc)

    @app.get("/api/settings/branding")
    def api_branding_get(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "branding": get_branding(node)}

    @app.put("/api/settings/branding")
    async def api_branding_put(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
        try:
            branding = update_branding(node, payload)
        except ConfigError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True, "branding": branding}

    @app.post("/api/settings/logo")
    async def api_logo_post(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        try:
            form = await request.form()
        except Exception:
            return JSONResponse({"ok": False, "error": "invalid_logo"}, status_code=400)
        upload = form.get("file") or form.get("logo")
        if upload is None or not hasattr(upload, "read"):
            return JSONResponse({"ok": False, "error": "logo_required"}, status_code=400)
        data = await upload.read()
        try:
            branding = save_logo(node, data)
        except ConfigError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True, "branding": branding}

    @app.delete("/api/settings/logo")
    def api_logo_delete(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return {"ok": True, "branding": delete_logo(node)}

    @app.get("/api/settings/logo")
    def api_logo_get(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        return _serve_logo(node)

    @app.get("/assets/logo.svg")
    def api_default_logo(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        from aimessbot.branding import packaged_logo

        packaged = packaged_logo()
        if not packaged.is_file():
            return JSONResponse({"ok": False, "error": "logo_missing"}, status_code=404)
        return FileResponse(
            packaged,
            media_type="image/svg+xml",
            filename="logo.svg",
            content_disposition_type="inline",
            headers=_logo_headers(),
        )

    @app.get("/v1/events")
    async def events(request: Request):
        denied = _local_or_deny(request)
        if denied is not None:
            return denied
        queue = node.notifier.subscribe()

        async def stream():
            try:
                yield "data: " + json.dumps({"event": "stream.open", "node_id": node.identity.node_id}) + "\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    while queue:
                        payload = queue.popleft()
                        yield "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
                    await asyncio.sleep(0.4)
            finally:
                node.notifier.unsubscribe(queue)

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


def _logo_headers() -> dict[str, str]:
    return {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        "Cache-Control": "no-store",
    }


def _serve_logo(node: Node):
    path, mime, name = active_logo(node)
    if not path.is_file():
        return JSONResponse({"ok": False, "error": "logo_missing"}, status_code=404)
    return FileResponse(
        path,
        media_type=mime,
        filename=name,
        content_disposition_type="inline",
        headers=_logo_headers(),
    )


def _api_error(exc: AimessError) -> JSONResponse:
    if isinstance(exc, ProtocolError):
        return JSONResponse({"ok": False, "error": exc.reason}, status_code=exc.status_code)
    if isinstance(exc, NotFoundError):
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)
    return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


async def _read_chat_send(request: Request) -> tuple[str, str | None, bool, object | None]:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        form = await request.form()
        body = str(form.get("body") or "")
        subject_raw = form.get("subject")
        subject = str(subject_raw) if subject_raw else None
        as_owner = parse_bool(form.get("as_owner") if form.get("as_owner") not in (None, "") else True)
        upload = form.get("file")
        if upload is not None and not hasattr(upload, "read"):
            upload = None
        if upload is not None and not getattr(upload, "filename", None):
            upload = None
        return body, subject, as_owner, upload
    payload = await request.json()
    if not isinstance(payload, dict):
        raise ConfigError("message payload must be an object")
    body = str(payload.get("body") or "")
    subject = payload.get("subject")
    if subject is not None:
        subject = str(subject)
    as_owner = parse_bool(payload.get("as_owner", True))
    return body, subject, as_owner, None


def _store_upload(node: Node, upload) -> Path:
    root = node.home / "uploads"
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    directory = root / uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    filename = safe_filename(getattr(upload, "filename", "") or "attachment.bin")
    path = directory / filename
    source = getattr(upload, "file", None)
    if source is None:
        raise ConfigError("empty_attachment")
    size = 0
    with path.open("wb") as handle:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            handle.write(block)
            size += len(block)
    os.chmod(path, 0o600)
    if size == 0:
        path.unlink(missing_ok=True)
        raise ConfigError("empty_attachment")
    return path


def _local_or_deny(request: Request):
    host = request.client.host if request.client else ""
    if host not in LOCAL_HOSTS:
        return JSONResponse(
            {"ok": False, "error": "local_only"},
            status_code=403,
        )
    return None


async def _outbox_loop(node: Node, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(node.flush_outbox)
        except Exception:
            logger.exception("Outbox flush failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            continue


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class ServerThread:
    """Run a node server on a background thread. Used by tests and ``aimess demo``."""

    def __init__(self, node: Node):
        self.node = node
        config = uvicorn.Config(
            create_app(node),
            host=str(node.config["listen_host"]),
            port=int(node.config["listen_port"]),
            log_level="warning",
            access_log=False,
        )
        self.server = uvicorn.Server(config)
        self.server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self.thread = threading.Thread(target=self.server.run, name="aimess-http", daemon=True)

    def start(self) -> None:
        self.thread.start()
        deadline = time.time() + 10
        url = f"http://127.0.0.1:{int(self.node.config['listen_port'])}/v1/health"
        last_error: Exception | None = None
        while time.time() < deadline:
            try:
                response = httpx.get(url, timeout=0.5)
                if response.status_code == 200:
                    return
            except Exception as exc:
                last_error = exc
            time.sleep(0.05)
        raise RuntimeError(f"AIMessBot server did not start: {last_error}")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def serve(node: Node) -> None:
    config = uvicorn.Config(
        create_app(node),
        host=str(node.config["listen_host"]),
        port=int(node.config["listen_port"]),
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)
    logger.info(
        "AIMessBot listening on http://%s:%s (public endpoint %s)",
        node.config["listen_host"],
        node.config["listen_port"],
        node.config["public_endpoint"],
    )
    server.run()
