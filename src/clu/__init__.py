from typing import Protocol

class Model(Protocol):
    def call(self, messages: list[dict[str, str]], **kwargs) -> dict: ...

class Agent(Protocol):
    def run(self, task: str) -> dict: ...
    
class Tool(Protocol):
    name: str

    def call(self, args: dict) -> dict: ...

__all__ = [
    "Model",
    "Agent",
    "Tool",
]
