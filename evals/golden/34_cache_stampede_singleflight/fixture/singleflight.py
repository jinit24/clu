class SingleFlight:
    def do(self, key, fn):
        return fn()
