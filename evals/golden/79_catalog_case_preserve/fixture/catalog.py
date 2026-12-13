class Catalog:
    def __init__(self, items):
        # items: list of {"id", "name"}
        self._items = {i["id"]: i["name"] for i in items}

    def search(self, query):
        # Bug: case-sensitive substring match
        return sorted(
            id for id, name in self._items.items() if query in name
        )

    def get(self, id):
        return self._items[id]
