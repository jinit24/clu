import unittest
from uploads import validate_upload

class TestUploads(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(validate_upload("a.PNG", 10))

    def test_ext(self):
        with self.assertRaises(ValueError):
            validate_upload("a.exe", 10)

    def test_size(self):
        with self.assertRaises(ValueError):
            validate_upload("a.jpg", 2_000_000)

if __name__ == "__main__":
    unittest.main()
