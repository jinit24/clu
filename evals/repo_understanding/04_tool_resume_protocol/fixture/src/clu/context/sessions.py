from pathlib import Path
from .jsonl import JsonlContext


class SessionStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def create(self, name):
        return JsonlContext(self.directory / f"{name}.jsonl"), False

    def resume(self, name):
        return JsonlContext(self.directory / f"{name}.jsonl", resume=True), True
