import json
from pathlib import Path


class JsonlContext:
    def __init__(self, path, resume=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._messages = []
        if resume and self.path.exists():
            with self.path.open(encoding="utf-8") as stream:
                for line in stream:
                    self._messages.append(json.loads(line))
        elif not resume:
            self.path.write_text("", encoding="utf-8")

    def add(self, message):
        item = dict(message)
        self._messages.append(item)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(item) + "\n")
            stream.flush()

    def messages(self):
        return [dict(message) for message in self._messages]
