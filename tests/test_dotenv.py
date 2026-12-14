import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.dotenv import load_dotenv
from clu.paths import install_root
from clu.run.factory import build_model


class DotenvTest(unittest.TestCase):
    def test_load_dotenv_sets_a_variable_that_was_not_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, ".env").write_text("OPENAI_API_KEY=from-dotenv\n")
            with patch.dict(os.environ, {}, clear=True):
                load_dotenv(Path(directory) / ".env")
                self.assertEqual(os.environ["OPENAI_API_KEY"], "from-dotenv")

    def test_load_dotenv_does_not_override_an_existing_variable(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, ".env").write_text("OPENAI_API_KEY=from-dotenv\n")
            with patch.dict(os.environ, {"OPENAI_API_KEY": "already-set"}):
                load_dotenv(Path(directory) / ".env")
                self.assertEqual(os.environ["OPENAI_API_KEY"], "already-set")

    def test_load_dotenv_finds_a_parent_file_when_cwd_has_none(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "src"
            nested.mkdir()
            (root / ".env").write_text("OPENAI_API_KEY=from-parent\n")
            previous = Path.cwd()
            try:
                os.chdir(nested)
                with patch.dict(os.environ, {}, clear=True):
                    load_dotenv()
                    self.assertEqual(os.environ["OPENAI_API_KEY"], "from-parent")
            finally:
                os.chdir(previous)

    def test_load_dotenv_keeps_the_nearer_file_when_a_parent_also_has_one(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "src"
            nested.mkdir()
            (root / ".env").write_text("OPENAI_API_KEY=from-parent\nOTHER=from-parent\n")
            (nested / ".env").write_text("OPENAI_API_KEY=from-child\n")
            previous = Path.cwd()
            try:
                os.chdir(nested)
                with patch.dict(os.environ, {}, clear=True):
                    load_dotenv()
                    self.assertEqual(os.environ["OPENAI_API_KEY"], "from-child")
                    self.assertEqual(os.environ["OTHER"], "from-parent")
            finally:
                os.chdir(previous)

    def test_load_dotenv_uses_the_install_when_the_working_tree_has_no_file(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / "install"
            install.mkdir()
            (install / ".env").write_text("OPENAI_API_KEY=from-install\n")
            work = Path(directory) / "elsewhere"
            work.mkdir()
            previous = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, {}, clear=True), patch(
                    "clu.dotenv.install_root", return_value=install
                ):
                    load_dotenv()
                    self.assertEqual(os.environ["OPENAI_API_KEY"], "from-install")
            finally:
                os.chdir(previous)

    def test_load_dotenv_prefers_a_nearer_file_over_the_install(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory) / "install"
            install.mkdir()
            (install / ".env").write_text("OPENAI_API_KEY=from-install\nOTHER=from-install\n")
            work = Path(directory) / "project"
            work.mkdir()
            (work / ".env").write_text("OPENAI_API_KEY=from-project\n")
            previous = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, {}, clear=True), patch(
                    "clu.dotenv.install_root", return_value=install
                ):
                    load_dotenv()
                    self.assertEqual(os.environ["OPENAI_API_KEY"], "from-project")
                    self.assertEqual(os.environ["OTHER"], "from-install")
            finally:
                os.chdir(previous)

    def test_install_root_follows_clu_root(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"CLU_ROOT": directory}):
                self.assertEqual(install_root(), Path(directory).resolve())

    def test_build_model_reads_dotenv_from_the_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, ".env").write_text("OPENAI_API_KEY=from-dotenv\n")
            previous = Path.cwd()
            seen = {}

            class FakeModel:
                def __init__(self, model, env_var, **kwargs):
                    seen["key"] = os.environ.get(env_var)

            try:
                os.chdir(directory)
                with patch.dict(os.environ, {}, clear=True), patch(
                    "clu.run.factory.OpenAIModel", FakeModel
                ):
                    build_model("openai", "gpt-4o-mini")
            finally:
                os.chdir(previous)

        self.assertEqual(seen["key"], "from-dotenv")


if __name__ == "__main__":
    unittest.main()
