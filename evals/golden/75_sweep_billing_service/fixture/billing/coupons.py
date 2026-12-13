def apply_coupon(total_cents, code):
    # SAVE10 => 10% off, floored; unknown => unchanged
    if code == "SAVE10":
        return total_cents  # bug: no discount
    return total_cents
