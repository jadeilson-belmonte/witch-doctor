from abc import ABC, abstractmethod
from typing import Protocol


class IDownloader(Protocol):
    def download(self) -> str: ...


class IStore(ABC):
    @abstractmethod
    def save(self) -> str:
        pass
