import concurrent.futures
import tempfile
import unittest
from pathlib import Path

from clu.context.sessions import SessionStore


class SessionStoreTest(unittest.TestCase):
    def test_concurrent_creation_reserves_distinct_files_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(Path(directory) / "sessions")
            count = 16
            with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
                sessions = list(pool.map(lambda _: store.create("same task"), range(count)))
            names = [name for name, _ in sessions]
            self.assertEqual(len(set(names)), count)
            for index, (name, context) in enumerate(sessions):
                context.add({"role": "user", "content": str(index)})
            for name, _ in sessions:
                context = store.open(name)
                self.assertEqual(len(context.messages()), 1)
            self.assertEqual(len(list((Path(directory) / "sessions").glob("*.jsonl"))), count)

    def test_session_file_permissions_are_private_on_posix(self):
        with tempfile.TemporaryDirectory() as directory:
            name, _ = SessionStore(Path(directory) / "sessions").create("private")
            if hasattr(Path, "chmod"):
                self.assertEqual((Path(directory) / "sessions" / f"{name}.jsonl").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
