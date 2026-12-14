import concurrent.futures
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_clu_root_sessions_are_found_from_another_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / "install"
            install.mkdir()
            work = Path(directory) / "work"
            nested = work / "nested"
            nested.mkdir(parents=True)
            previous = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, {"CLU_ROOT": str(install)}):
                    name, context = SessionStore().create("install clu globally")
                    context.add({"role": "user", "content": "hello"})
                    os.chdir(nested)
                    resumed = SessionStore().open(name)
                    self.assertEqual(resumed.messages()[0]["content"], "hello")
                    self.assertEqual(resumed.path.parent, (install / ".clu" / "sessions").resolve())
            finally:
                os.chdir(previous)

    def test_sessions_follow_the_git_root_when_clu_root_is_unset(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory) / "repo"
            nested = repo / "src"
            nested.mkdir(parents=True)
            (repo / ".git").mkdir()
            previous = Path.cwd()
            env = os.environ.copy()
            env.pop("CLU_ROOT", None)
            try:
                os.chdir(nested)
                with patch.dict(os.environ, env, clear=True):
                    store = SessionStore()
                self.assertEqual(store.directory, (repo / ".clu" / "sessions").resolve())
            finally:
                os.chdir(previous)

    def test_implicit_store_uses_configured_checkout_from_other_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / "checkout"
            elsewhere = Path(directory) / "elsewhere"
            checkout.mkdir()
            elsewhere.mkdir()
            previous = Path.cwd()
            try:
                os.chdir(elsewhere)
                with patch.dict(os.environ, {"CLU_ROOT": str(checkout)}):
                    store = SessionStore()
                self.assertEqual(store.directory, (checkout / ".clu" / "sessions").resolve())
            finally:
                os.chdir(previous)

    def test_session_file_permissions_are_private_on_posix(self):
        with tempfile.TemporaryDirectory() as directory:
            name, _ = SessionStore(Path(directory) / "sessions").create("private")
            if hasattr(Path, "chmod"):
                self.assertEqual((Path(directory) / "sessions" / f"{name}.jsonl").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
