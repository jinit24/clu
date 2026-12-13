class Registry:
    def __init__(self):
        self._hooks = []

    def register(self, fn, priority=100):
        self._hooks.append((priority, fn))

    def run(self, value):
        for _, fn in sorted(self._hooks, key=lambda x: x[0], reverse=True):
            value = fn(value)
        return value
