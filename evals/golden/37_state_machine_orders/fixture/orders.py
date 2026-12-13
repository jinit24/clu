class Order:
    def __init__(self):
        self.status = "new"

    def transition(self, to):
        self.status = to
