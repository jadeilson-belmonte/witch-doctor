from typing import Protocol


class IRepo(Protocol):
    def get(self) -> str: ...
