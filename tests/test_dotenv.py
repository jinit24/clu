import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.dotenv import load_dotenv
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
