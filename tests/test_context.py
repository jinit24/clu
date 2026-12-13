import unittest

from clu.context import InMemoryContext


class InMemoryContextTest(unittest.TestCase):
    def test_add_keeps_messages_in_order(self):
        context = InMemoryContext()
        system = {"role": "system", "content": "rules"}
        user = {"role": "user", "content": "hello"}

        context.add(system, user)

        self.assertEqual(context.messages(), [system, user])
        self.assertIs(context.messages()[0], system)

    def test_clear_drops_every_message(self):
        context = InMemoryContext()
        context.add({"role": "user", "content": "hello"})

        context.clear()

        self.assertEqual(context.messages(), [])


if __name__ == "__main__":
    unittest.main()
