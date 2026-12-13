class LRU:
    def __init__(self, capacity):
        self.capacity = capacity
        self._data = {}
        self._order = []

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        if key not in self._data and len(self._data) >= self.capacity:
            old = self._order.pop(0)
            del self._data[old]
        if key not in self._data:
            self._order.append(key)
        self._data[key] = value
