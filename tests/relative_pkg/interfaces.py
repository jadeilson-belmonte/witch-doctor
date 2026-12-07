from abc import ABC, abstractmethod
from typing import Protocol


class IRepo(Protocol):
    def get(self) -> str: ...


class IClock(ABC):
    @abstractmethod
    def now(self) -> str: ...
