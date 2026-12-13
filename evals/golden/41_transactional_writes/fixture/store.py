from pathlib import Path

class Store:
    def __init__(self, path):
        self.path = Path(path)

    def set(self, key, value):
        data = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                k, v = line.split("=", 1)
                data[k] = v
        data[key] = value
        self.path.write_text("".join(f"{k}={v}\n" for k, v in data.items()))

    def get(self, key, default=None):
        if not self.path.exists():
            return default
        for line in self.path.read_text().splitlines():
            k, v = line.split("=", 1)
            if k == key:
                return v
        return default
