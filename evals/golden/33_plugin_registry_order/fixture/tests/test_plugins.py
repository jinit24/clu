import unittest
from plugins import Registry

class TestPlugins(unittest.TestCase):
    def test_order(self):
        r = Registry()
        r.register(lambda x: x + "b", priority=20)
        r.register(lambda x: x + "a", priority=10)
        self.assertEqual(r.run(""), "ab")

if __name__ == "__main__":
    unittest.main()
