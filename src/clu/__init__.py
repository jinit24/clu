from typing import Protocol

from clu.context.protocol import Context

class Model(Protocol):
    def call(self, messages: list[dict[str, str]], **kwargs) -> dict: ...

class Agent(Protocol):
    def run(self, task: str) -> dict: ...
    
class Tool(Protocol):
    name: str

    def call(self, args: dict) -> dict: ...

__all__ = [
    "Context",
    "Model",
    "Agent",
    "Tool",
]
