"""Chunk files on disk. SQLite stores metadata only."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
import uuid
from pathlib import Path

from aimessbot.util import safe_filename, sha256_file


class AttachmentStore:
    def __init__(self, home: Path):
        self.root = home / "attachments"
        self.root.mkdir(parents=True, exist_ok=True)

    def new_id(self) -> str:
        return "att_" + uuid.uuid4().hex

    def import_outgoing(self, source: Path, chunk_size: int, attachment_id: str | None = None) -> dict:
        if not source.is_file():
            raise FileNotFoundError(source)
        attachment_id = attachment_id or self.new_id()
        filename = safe_filename(source.name)
        base = self.root / "out" / attachment_id
        chunks = base / "chunks"
        chunks.mkdir(parents=True, exist_ok=True)
        dest = base / filename
        digest = hashlib.sha256()
        size = 0
        with source.open("rb") as src, dest.open("wb") as out:
            for block in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(block)
                out.write(block)
                size += len(block)
        os.chmod(dest, 0o600)
        chunk_meta = []
        with dest.open("rb") as src:
            index = 0
            while True:
                data = src.read(chunk_size)
                if index > 0 and data == b"":
                    break
                part = chunks / f"{index}.part"
                part.write_bytes(data)
                os.chmod(part, 0o600)
                chunk_meta.append(
                    {
                        "index": index,
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "path": str(part),
                        "size": len(data),
                    }
                )
                index += 1
                if data == b"" or len(data) < chunk_size:
                    break
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return {
            "id": attachment_id,
            "filename": filename,
            "mime": mime,
            "size": size,
            "sha256": digest.hexdigest(),
            "chunk_size": chunk_size,
            "total_chunks": len(chunk_meta),
            "chunks": chunk_meta,
            "path": str(dest),
        }

    def write_incoming_chunk(self, attachment_id: str, index: int, data: bytes) -> Path:
        directory = self.root / "in" / attachment_id / "chunks"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{index}.part"
        path.write_bytes(data)
        os.chmod(path, 0o600)
        return path

    def assemble(self, attachment_id: str, filename: str, total_chunks: int, expected_sha256: str) -> tuple[Path, str]:
        """Concatenate chunk files and return ``(path, sha256)``.

        The caller compares the returned digest with ``expected_sha256`` and
        decides whether the file is complete. Assembly streams to disk so the
        full object is not held in memory.
        """
        filename = safe_filename(filename)
        base = self.root / "in" / attachment_id
        dest = base / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as out:
            for index in range(total_chunks):
                part = base / "chunks" / f"{index}.part"
                with part.open("rb") as src:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
        os.chmod(dest, 0o600)
        return dest, sha256_file(dest)

    def resolve_download(self, stored_path: str) -> Path:
        root = self.root.resolve()
        path = Path(stored_path).resolve()
        path.relative_to(root)
        return path
