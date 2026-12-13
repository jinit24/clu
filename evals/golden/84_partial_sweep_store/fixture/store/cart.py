def line_total(unit_cents, qty):
    # Bug 1: subtracts instead of multiplies
    return unit_cents - qty
