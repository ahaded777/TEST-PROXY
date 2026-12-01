"""Reentrant file lock shared by desktop and relay processes."""
import os
import threading
import time
from pathlib import Path


class StateLock:
    def __init__(self, path):
        self.path = Path(path).with_name('.' + Path(path).name + '.lock')
        self.thread = threading.RLock()
        self.depth = 0
        self.file = None

    def __enter__(self):
        self.thread.acquire()
        try:
            if not self.depth:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.file = self.path.open('a+b')
                if not self.path.stat().st_size:
                    self.file.write(b'0')
                    self.file.flush()
                deadline = time.monotonic() + 8
                while True:
                    try:
                        self.file.seek(0)
                        if os.name == 'nt':
                            import msvcrt
                            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise OSError('Local inventory is busy. Please retry.') from None
                        time.sleep(.025)
            self.depth += 1
            return self
        except BaseException:
            if self.file is not None and not self.depth:
                self.file.close()
                self.file = None
            self.thread.release()
            raise

    def __exit__(self, *args):
        self.depth -= 1
        try:
            if not self.depth:
                try:
                    self.file.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
                finally:
                    self.file.close()
                    self.file = None
        finally:
            self.thread.release()
