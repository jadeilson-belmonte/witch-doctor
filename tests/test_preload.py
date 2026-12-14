import sys

import pytest

from tests.lazy_pkg import broken_registrations, registrations
from tests.lazy_pkg.interfaces import IDownloader, IStore
from witch_doctor import CURRENT, DEFAULT, InjectionType, WitchDoctor

HANDLER = "tests.lazy_pkg.handler"


@pytest.fixture(autouse=True)
def forget_handler_module():
    sys.modules.pop(HANDLER, None)
    yield
    sys.modules.pop(HANDLER, None)


def _registered(interface, container_name=CURRENT):
    return WitchDoctor._injection_map[container_name][interface]


def test_preload_imports_and_caches_the_lazy_implementation():
    registrations.relative()
    WitchDoctor.load_container()
    assert HANDLER not in sys.modules

    WitchDoctor.preload()

    assert HANDLER in sys.modules
    assert _registered(IDownloader)["cls"] is sys.modules[HANDLER].Downloader
    assert WitchDoctor.resolve(IDownloader).download() == "ccb"


@pytest.mark.parametrize(
    "injection_type", [InjectionType.FACTORY, InjectionType.SINGLETON]
)
def test_preload_does_not_instantiate(injection_type):
    registrations.counting(injection_type)
    WitchDoctor.load_container()

    WitchDoctor.preload()

    assert sys.modules[HANDLER].CountingDownloader.created == 0
    assert WitchDoctor._singletons == {}


def test_preload_does_not_call_factory_functions():
    calls = []

    class Store(IStore):
        def save(self) -> str:
            return "ccb"

    def build_store() -> IStore:
        calls.append(1)
        return Store()

    WitchDoctor.register(IStore, build_store, InjectionType.SINGLETON)
    WitchDoctor.load_container()

    WitchDoctor.preload()

    assert calls == []
    assert WitchDoctor._singletons == {}


def test_preload_raises_when_the_implementation_does_not_implement_the_interface():
    registrations.not_implemented()
    WitchDoctor.load_container()
    with pytest.raises(TypeError) as error:
        WitchDoctor.preload()
    assert error.value.args == ("Class reference not implements IDownloader",)


def test_preload_import_error_points_to_the_import_statement():
    broken_registrations.missing_module()
    WitchDoctor.load_container()
    with pytest.raises(ImportError) as error:
        WitchDoctor.preload()
    message = str(error.value)
    assert "broken_registrations.py:9:" in message
    assert "`from .moved_away import Downloader` failed" in message


def test_preload_of_a_named_container_is_shared_with_the_current_one():
    registrations.relative()
    WitchDoctor.load_container()

    WitchDoctor.preload(DEFAULT)

    assert _registered(IDownloader)["cls"] is sys.modules[HANDLER].Downloader


def test_preload_twice_imports_once():
    registrations.relative()
    WitchDoctor.load_container()
    WitchDoctor.preload()
    loaded = _registered(IDownloader)["cls"]
    sys.modules.pop(HANDLER)

    WitchDoctor.preload()

    assert HANDLER not in sys.modules
    assert _registered(IDownloader)["cls"] is loaded


def test_preload_returns_the_class_for_chaining():
    assert WitchDoctor.preload() is WitchDoctor


def test_preload_of_an_unknown_container_raises():
    with pytest.raises(TypeError) as error:
        WitchDoctor.preload("tenant-that-does-not-exist")
    assert error.value.args == ("Container not registered",)
