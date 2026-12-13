from .client import InventoryClient


def inventory_command(args, transport):
    client = InventoryClient(transport)
    return client.list_inventory(page=args.page)
