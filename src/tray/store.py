import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MAX_BODY = 256 * 1024


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Store:
    def __init__(self, root):
        self.root = Path(root).absolute()

    def path(self, *parts):
        path = self.root
        for part in ("", *parts):
            path = path / part
            if path.is_symlink():
                raise ValueError("Symlinks are not supported in the handoff store")
        return path

    @contextmanager
    def locked(self):
        root = self.path()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise ValueError("Store must be owned by the current user with mode 0700")
        fd = os.open(self.path(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def save(self, key, title, markdown, project="", expected_revision=0):
        self.document(key)
        if not title.strip() or len(title) > 300 or len(project) > 100:
            raise ValueError(
                "A title of 1-300 characters and project up to 100 characters are required"
            )
        if not markdown.strip() or len(markdown.encode("utf-8")) > MAX_BODY:
            raise ValueError("Markdown must be nonempty and at most 256 KiB")
        if expected_revision < 0:
            raise ValueError("expected_revision must be nonnegative")
        with self.locked():
            revisions = self.revisions(key)
            latest = self.read(key) if revisions else None
            content = {"title": title, "project": project, "markdown": markdown}
            if latest and all(latest[k] == v for k, v in content.items()):
                return {k: v for k, v in latest.items() if k != "markdown"}
            current = revisions[-1] if revisions else 0
            if current != expected_revision:
                raise ValueError(
                    f"Revision conflict: expected {expected_revision}, current {current}; read before revising"
                )
            revision = current + 1
            if revision > 99999999:
                raise ValueError("Revision limit reached")
            metadata = {
                "key": key,
                "revision": revision,
                "title": title,
                "project": project,
                "saved_at": datetime.now(UTC).isoformat(),
                "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
            }
            document = self.document(key)
            document.mkdir(mode=0o700, exist_ok=True)
            sync_dir(self.root)
            pending = Path(tempfile.mkdtemp(prefix=".pending-", dir=document))
            try:
                for name, data in {
                    "handoff.md": markdown,
                    "metadata.json": json.dumps(metadata, ensure_ascii=False) + "\n",
                }.items():
                    fd = os.open(
                        pending / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                    )
                    with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                sync_dir(pending)
                os.rename(pending, document / f"{revision:08d}")
                sync_dir(document)
            finally:
                if pending.exists():
                    shutil.rmtree(pending)
            return metadata
