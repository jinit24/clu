import unittest
from graph import topo_sort

class TestGraph(unittest.TestCase):
    def test_order(self):
        order = topo_sort({"c": ["a", "b"], "a": [], "b": ["a"]})
        self.assertLess(order.index("a"), order.index("b"))
        self.assertLess(order.index("b"), order.index("c"))

    def test_cycle(self):
        with self.assertRaises(ValueError):
            topo_sort({"a": ["b"], "b": ["a"]})

if __name__ == "__main__":
    unittest.main()
