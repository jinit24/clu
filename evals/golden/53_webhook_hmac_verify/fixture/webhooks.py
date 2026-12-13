import hashlib

def verify_signature(secret, body, header):
    # Bug: uses md5 and == comparison, ignores sha256= prefix handling.
    digest = hashlib.md5(secret.encode() + body).hexdigest()
    return header == digest
