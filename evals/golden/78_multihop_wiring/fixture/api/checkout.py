from api.convert import dollars_to_cents
from payments.charge import charge

def checkout(cart):
    """cart = {"dollars": number} -> cents charged."""
    cents = dollars_to_cents(cart["dollars"])
    return {"charged_cents": charge(cents)}
