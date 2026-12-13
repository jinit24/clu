def with_tax(amount, rate=0.1):
    return amount * rate  # bug: should be amount * (1+rate)
