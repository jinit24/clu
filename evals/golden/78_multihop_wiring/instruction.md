# Bug: checkout charges the wrong amount

End-to-end `api.checkout(cart)` should charge **cents**. The payment leaf
`payments.charge(cents)` is believed correct. Something in the wiring or
conversion path is wrong.

Do not modify tests. Explore the package and fix production code.
When done, respond without tool calls.
