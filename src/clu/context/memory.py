class InMemoryContext:
    """Conversation context held only in memory."""

    def __init__(self) -> None:
        self._messages: list[dict] = []

    def add(self, *messages: dict) -> None:
        self._messages.extend(messages)

    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        self._messages.clear()
