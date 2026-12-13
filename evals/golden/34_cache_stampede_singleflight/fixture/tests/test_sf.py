import threading
import time
import unittest
from singleflight import SingleFlight

class TestSF(unittest.TestCase):
    def test_coalesce(self):
        """True in-flight coalesce: owner blocks inside fn until all callers enter do()."""
        sf = SingleFlight()
        calls = []
        start = threading.Barrier(3)
        in_fn = threading.Event()
        release = threading.Event()
        entered = 0
        entered_lock = threading.Lock()

        def work():
            calls.append(1)
            in_fn.set()
            if not release.wait(timeout=2):
                raise TimeoutError("release not signaled")
            return 42

        results = []
        errors = []

        def runner():
            nonlocal entered
            try:
                start.wait(timeout=2)
                with entered_lock:
                    entered += 1
                results.append(sf.do("k", work))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=runner) for _ in range(3)]
        for t in threads:
            t.start()
        self.assertTrue(in_fn.wait(timeout=2), "owner never entered fn")
        deadline = time.time() + 2
        while time.time() < deadline:
            with entered_lock:
                if entered >= 3:
                    break
            time.sleep(0.001)
        else:
            self.fail(f"only {entered} callers entered do()")
        release.set()
        for t in threads:
            t.join(timeout=2)
            self.assertFalse(t.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results, [42, 42, 42])
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()
