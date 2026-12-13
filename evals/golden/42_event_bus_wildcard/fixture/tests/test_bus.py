import unittest
from bus import Bus

class TestBus(unittest.TestCase):
    def test_wildcard(self):
        bus = Bus()
        got = []
        bus.subscribe("user.*", got.append)
        bus.publish("user.created", {"id": 1})
        bus.publish("user", {"id": 2})
        bus.publish("user.created.extra", {"id": 3})
        self.assertEqual(got, [{"id": 1}])

if __name__ == "__main__":
    unittest.main()
