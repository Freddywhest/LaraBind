"""Kill a disposable PHP worker and check redelivery from a durable Laravel queue."""
from contextlib import closing
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import unittest

fixture = Path(__file__).resolve().with_suffix(".php")
extension = fixture.parents[2] / "target/interop/larabind.so"


class Recovery(unittest.TestCase):
    def test_worker_death_around_commit(self):
        for flag in (f"extension={extension}", "ffi.enable=1"):
            for point in ("before", "after"):
                with self.subTest(flag=flag, point=point), tempfile.TemporaryDirectory() as temp:
                    path = Path(temp) / "queue.sqlite"
                    with closing(sqlite3.connect(path)) as db:
                        db.executescript("""
                            CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT,
                                payload TEXT, attempts INTEGER, reserved_at INTEGER,
                                available_at INTEGER, created_at INTEGER);
                            CREATE TABLE effects (operation TEXT PRIMARY KEY, value INTEGER, attempt INTEGER);
                        """)
                        args = ["php", "-d", flag, fixture, path]
                        first = subprocess.run([*args, point], capture_output=True, text=True, timeout=30)
                        self.assertEqual(first.returncode, -signal.SIGKILL, first.stdout + first.stderr)
                        rows = db.execute("SELECT * FROM effects").fetchall()
                        self.assertEqual(rows, [] if point == "before" else [("invoice-1", 41, 1)])
                        retry = subprocess.run([*args, "recover"], capture_output=True, text=True, timeout=30)
                        self.assertEqual(retry.returncode, 0, retry.stderr)
                        self.assertEqual(retry.stdout.strip(), "recovered", retry.stderr)
                        self.assertEqual(db.execute("SELECT * FROM effects").fetchall(),
                                         [("invoice-1", 41, 2 if point == "before" else 1)])
                        self.assertEqual(db.execute("SELECT * FROM jobs").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
