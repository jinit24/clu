import unittest
from settings import FILE_UPLOAD_PERMISSIONS

class TestSettings(unittest.TestCase):
    def test_default(self):
        self.assertEqual(FILE_UPLOAD_PERMISSIONS, 0o644)

if __name__ == "__main__":
    unittest.main()
