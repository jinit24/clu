class RingBuffer:
    def __init__(self, capacity):
        self.capacity = capacity
        self._data = []

    def push(self, item):
        self._data.append(item)

    def pop(self):
        return self._data.pop(0)

    def __len__(self):
        return len(self._data)
