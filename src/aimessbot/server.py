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

import httpx
import uvicorn
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from aimessbot.dashboard import DASHBOARD_HTML
from aimessbot.errors import AimessError, NotFoundError, ProtocolError
from aimessbot.node import Node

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
