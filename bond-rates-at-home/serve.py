"""Tiny static preview server. Run: python3 serve.py [port]"""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import os
import sys

root = Path(__file__).resolve().parent
os.chdir(root)
port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
print(f"Preview at http://127.0.0.1:{port}")
ThreadingHTTPServer(("127.0.0.1", port), SimpleHTTPRequestHandler).serve_forever()
