from .config import page_size


class InventoryClient:
    def __init__(self, transport):
        self.transport = transport

    def list_inventory(self, page=1):
        return self.transport.get("/inventory", params={"page": page, "per_page": page_size()})
