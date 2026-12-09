"""Transactional JSON storage shared by Gunicorn workers on one Linux VM."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile


class JsonStore:
    def __init__(self, path, seed):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_suffix(".lock")
        with self._lock(exclusive=True):
            if not self.path.exists():
                self._save(seed)

    @contextmanager
    def _lock(self, *, exclusive):
        # The lock file has a stable inode across replacement of the JSON file.
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            yield

    def _read(self):
        with self.path.open(encoding="utf-8") as data:
            return json.load(data)

    def read(self):
        with self._lock(exclusive=False):
            return self._read()

    def change(self, action):
        with self._lock(exclusive=True):
            data = self._read()
            result = action(data)
            self._save(data)
            return result

    def _save(self, data):
        fd, scratch = tempfile.mkstemp(prefix=".state-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False, separators=(",", ":"))
                output.flush()
                os.fsync(output.fileno())
            os.replace(scratch, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(scratch).unlink(missing_ok=True)
