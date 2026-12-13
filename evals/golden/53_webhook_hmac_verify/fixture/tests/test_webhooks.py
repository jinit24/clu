import hashlib
import hmac
import unittest
from webhooks import verify_signature

class TestWebhooks(unittest.TestCase):
    def test_ok(self):
        secret = "topsecret"
        body = b'{"a":1}'
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_signature(secret, body, sig))

    def test_bad(self):
        self.assertFalse(verify_signature("x", b"{}", "sha256=" + "0"*64))

if __name__ == "__main__":
    unittest.main()
