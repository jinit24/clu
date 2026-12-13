class Store:
    def __init__(self):
        self.rows = {}

    def add(self, id, name):
        self.rows[id] = {"id": id, "name": name, "deleted_at": None}

    def delete(self, id):
        if id in self.rows:
            del self.rows[id]  # bug: hard delete

    def list_active(self):
        return list(self.rows.values())
