import tempfile
import unittest
from db import connect

class TestDb(unittest.TestCase):
    def test_fk(self):
        with tempfile.NamedTemporaryFile() as f:
            conn = connect(f.name)
            val = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            self.assertEqual(val, 1)
            conn.close()

if __name__ == "__main__":
    unittest.main()
