import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from clu.tools import BashTool


class BashToolTest(unittest.TestCase):
    def test_call_runs_command_and_returns_output(self):
        tool = BashTool()

        result = tool.call({"command": "printf hello"})

        self.assertEqual(result["command"], "printf hello")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["stdout"], "hello")
        self.assertEqual(result["stderr"], "")
        self.assertFalse(result["timed_out"])

    def test_call_returns_nonzero_exit_code(self):
        tool = BashTool()

        result = tool.call({"command": "exit 7"})

        self.assertEqual(result["exit_code"], 7)
        self.assertFalse(result["timed_out"])

    def test_call_exposes_current_python_on_path(self):
        tool = BashTool()
        python_dir = str(Path(sys.executable).parent)
        path_without_python = os.pathsep.join(
            entry for entry in os.environ.get("PATH", "").split(os.pathsep)
            if entry and entry != python_dir
        )

        with patch.dict(os.environ, {"PATH": path_without_python}):
            result = tool.call({"command": "python -c 'print(\"ok\")'"})

        self.assertEqual(result["exit_code"], 0, result["stderr"])
        self.assertEqual(result["stdout"], "ok\n")


if __name__ == "__main__":
    unittest.main()
