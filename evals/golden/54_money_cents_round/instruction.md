# Bug: money math uses floats

`apply_discount_cents(price_cents, percent)` returns integer cents after percent
discount, rounding half-up (e.g. 0.5 cent -> up).

Fix `money.py` (avoid float binary error). Do not modify tests.
When done, respond without tool calls.
