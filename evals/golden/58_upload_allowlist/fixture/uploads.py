def validate_upload(filename, size_bytes, allowed_exts=None, max_bytes=1_000_000):
    allowed_exts = allowed_exts or {".png", ".jpg"}
    if size_bytes > max_bytes:
        raise ValueError("too large")
    return True
