def line_total(qty, unit_cents):
    return qty * unit_cents + 1  # bug: +1

def invoice_total(lines, tax_bps=0):
    # tax_bps: 250 = 2.50%
    sub = sum(line_total(q, u) for q, u in lines)
    tax = sub * tax_bps // 10000
    return sub + tax
