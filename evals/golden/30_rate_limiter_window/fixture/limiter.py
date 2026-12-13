class RateLimiter:
    def __init__(self, limit, window):
        self.limit = limit
        self.window = window
        self.times = []

    def allow(self, now):
        self.times.append(now)
        return len(self.times) <= self.limit
