import unittest
from orders import Order

class TestOrders(unittest.TestCase):
    def test_happy(self):
        o = Order()
        o.transition("paid")
        o.transition("shipped")
        o.transition("done")
        self.assertEqual(o.status, "done")

    def test_illegal(self):
        o = Order()
        with self.assertRaises(ValueError):
            o.transition("shipped")

if __name__ == "__main__":
    unittest.main()
