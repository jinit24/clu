import re
import unittest
from metrics import metric_name

class TestMetrics(unittest.TestCase):
    def test_sanitize(self):
        name = metric_name("http.requests-total")
        self.assertEqual(name, "http_requests_total")
        self.assertRegex(name, r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")

    def test_prefix(self):
        self.assertEqual(metric_name("9lives"), "m_9lives")

if __name__ == "__main__":
    unittest.main()
