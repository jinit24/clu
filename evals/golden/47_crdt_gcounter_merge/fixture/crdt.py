class GCounter:
    def __init__(self):
        self.counts = {}

    def inc(self, replica, n=1):
        self.counts[replica] = self.counts.get(replica, 0) + n

    def value(self):
        return sum(self.counts.values())

    def merge(self, other):
        for k, v in other.counts.items():
            self.counts[k] = self.counts.get(k, 0) + v  # bug: should be max
