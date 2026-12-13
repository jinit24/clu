import unittest
from qdp import parse_command

class TestPublic(unittest.TestCase):
    def test_upper(self):
        self.assertEqual(parse_command("READ SERR 1 2")["cols"], [1, 2])

if __name__ == "__main__":
    unittest.main()
