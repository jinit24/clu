import unittest
from uploads import allowed

class TestPublic(unittest.TestCase):
    def test_upper(self):
        self.assertTrue(allowed("Photo.PNG", {".png", ".jpg"}))

if __name__ == "__main__":
    unittest.main()
