import threading
import unittest
from singleflight import SingleFlight

class TestSF(unittest.TestCase):
    def test_coalesce(self):
        sf = SingleFlight()
        calls = []
        barrier = threading.Barrier(3)

        def work():
            calls.append(1)
            return 42

        results = []

        def runner():
            barrier.wait()
            results.append(sf.do("k", work))

        threads = [threading.Thread(target=runner) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [42, 42, 42])
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()
