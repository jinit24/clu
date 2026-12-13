class Bus:
    def __init__(self):
        self._subs = []

    def subscribe(self, topic, fn):
        self._subs.append((topic, fn))

    def publish(self, topic, payload):
        for t, fn in self._subs:
            if t == topic:
                fn(payload)
