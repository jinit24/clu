# Bug: upload validation incomplete

`validate_upload(filename, size_bytes, allowed_exts={".png",".jpg"}, max_bytes=1_000_000)`
raises ValueError if extension (lowercased) not allowed or size exceeds max.
Empty filename or missing extension also invalid.

Fix `uploads.py`. Do not modify tests.
When done, respond without tool calls.
