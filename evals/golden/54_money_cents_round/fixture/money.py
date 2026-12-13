def apply_discount_cents(price_cents, percent):
    # Bug: float dollars path loses cents (e.g. 1010 @ 10% -> 908).
    dollars = price_cents / 100.0
    return int(dollars * (1 - percent / 100) * 100)
