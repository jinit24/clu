class IdempotencyStore:
    def __init__(self):
        self._data = {}

    def begin(self, key):
        return None

    def complete(self, key, response):
        self._data[key] = response
