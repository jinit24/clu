class JobQueue:
    def __init__(self, jobs):
        self.pending = list(jobs)
        self.completed = []

    def pop(self):
        return self.pending.pop(0) if self.pending else None

    def complete(self, job):
        self.completed.append(job)
