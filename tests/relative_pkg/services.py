from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from witch_doctor import WitchDoctor

from . import interfaces
from .interfaces import IClock

if TYPE_CHECKING:
    from .interfaces import IRepo


@WitchDoctor.injection
def type_checking_only(repo: IRepo):
    return repo.get()


@WitchDoctor.injection
def runtime_import(clock: IClock, value: int = 1):
    return clock.now(), value


@WitchDoctor.injection
def module_attribute(repo: interfaces.IRepo):
    return repo.get()


@WitchDoctor.injection
def forward_reference(pinger: IPinger):
    return pinger.ping()


class IPinger(Protocol):
    def ping(self) -> str: ...
