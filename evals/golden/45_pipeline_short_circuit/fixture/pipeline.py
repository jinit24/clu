class Result:
    def __init__(self, ok, value=None, error=None):
        self.ok = ok
        self.value = value
        self.error = error

class Pipeline:
    def __init__(self, stages):
        self.stages = stages

    def run(self, value):
        for stage in self.stages:
            value = stage(value)
        return value
