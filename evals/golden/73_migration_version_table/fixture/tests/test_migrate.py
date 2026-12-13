import sqlite3
import unittest
from migrate import apply

class TestMigrate(unittest.TestCase):
    def test_once(self):
        conn = sqlite3.connect(":memory:")
        calls = []

        def fn(c):
            calls.append(1)
            c.execute("CREATE TABLE IF NOT EXISTS t(x INT)")

        apply(conn, "001", fn)
        apply(conn, "001", fn)
        self.assertEqual(calls, [1])
        rows = conn.execute("SELECT name FROM schema_migrations").fetchall()
        self.assertEqual(rows, [("001",)])

if __name__ == "__main__":
    unittest.main()
