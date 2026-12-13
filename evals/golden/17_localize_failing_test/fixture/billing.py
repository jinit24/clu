def apply_discount(price, percent):
    # Bug: treats percent as fraction already.
    return price * (1 - percent)
