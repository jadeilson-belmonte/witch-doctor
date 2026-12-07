from abc import ABC, abstractmethod

import pytest

from witch_doctor import InjectionType, WitchDoctor


class IRepo(ABC):
    @abstractmethod
    def get(self) -> str: ...


class IClock(ABC):
    @abstractmethod
    def now(self) -> str: ...


class Repo(IRepo):
    def get(self) -> str:
        return "registered"


class Clock(IClock):
    def now(self) -> str:
        return "now"


class ManualRepo(IRepo):
    def get(self) -> str:
        return "manual"


@pytest.fixture(autouse=True)
def registered():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.register(IClock, Clock, InjectionType.FACTORY)
    WitchDoctor.load_container()


def test_dependency_passed_positionally_is_not_injected_again():
    @WitchDoctor.injection
    def handler(repo: IRepo):
        return repo.get()

    assert handler(ManualRepo()) == "manual"
    assert handler() == "registered"


def test_only_params_not_reached_by_positional_args_are_injected():
    @WitchDoctor.injection
    def handler(value: int, repo: IRepo, clock: IClock):
        return value, repo.get(), clock.now()

    assert handler(1) == (1, "registered", "now")
    assert handler(1, ManualRepo()) == (1, "manual", "now")
    assert handler(1, clock=Clock()) == (1, "registered", "now")


def test_method_with_positional_dependency():
    class Service:
        @WitchDoctor.injection
        def run(self, repo: IRepo):
            return repo.get()

    assert Service().run() == "registered"
    assert Service().run(ManualRepo()) == "manual"


def test_keyword_only_param_is_injected_alongside_positional_args():
    @WitchDoctor.injection
    def handler(*items: int, repo: IRepo):
        return sum(items), repo.get()

    assert handler(1, 2, 3) == (6, "registered")


def test_variadic_params_are_never_injected():
    @WitchDoctor.injection
    def handler(*repos: IRepo, **named: IRepo):
        return repos, named

    assert handler() == ((), {})
