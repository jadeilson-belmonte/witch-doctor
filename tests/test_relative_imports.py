import importlib.util
import sys
from pathlib import Path

import pytest

from tests.relative_pkg import interfaces, services
from tests.relative_pkg.interfaces import IClock, IRepo
from tests.relative_pkg.other import interfaces as other_interfaces
from witch_doctor import InjectionType, WitchDoctor


class Repo:
    def get(self) -> str:
        return "repo"


class OtherRepo:
    def get(self) -> str:
        return "other"


class Clock(IClock):
    def now(self) -> str:
        return "now"


class Pinger:
    def ping(self) -> str:
        return "pong"


def test_injects_interface_imported_only_under_type_checking():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert services.type_checking_only() == "repo"


def test_injects_string_annotation_imported_at_runtime():
    WitchDoctor.register(IClock, Clock, InjectionType.SINGLETON)
    WitchDoctor.load_container()
    assert services.runtime_import() == ("now", 1)
    assert services.runtime_import(value=2) == ("now", 2)


def test_injects_module_attribute_annotation():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert services.module_attribute() == "repo"


def test_injects_forward_reference_defined_after_decorator():
    WitchDoctor.register(services.IPinger, Pinger, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert services.forward_reference() == "pong"


def test_explicit_kwarg_is_not_overwritten():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert services.type_checking_only(repo=OtherRepo()) == "other"


def test_unregistered_string_annotation_is_not_injected():
    WitchDoctor.load_container()
    with pytest.raises(TypeError, match="missing 1 required positional argument"):
        services.type_checking_only()


def test_ambiguous_name_raises():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.register(other_interfaces.IRepo, OtherRepo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    with pytest.raises(TypeError, match="Ambiguous interface 'IRepo'"):
        services.type_checking_only()


def test_qualified_name_disambiguates():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.register(other_interfaces.IRepo, OtherRepo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert services.module_attribute() == "repo"
    assert WitchDoctor.resolve("other.interfaces.IRepo").get() == "other"


@pytest.mark.parametrize(
    "name", ["IRepo", "interfaces.IRepo", "tests.relative_pkg.interfaces.IRepo"]
)
def test_resolve_by_name(name):
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(name).get() == "repo"


def test_resolve_by_unknown_name_raises():
    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    with pytest.raises(TypeError, match="Interface was not registered"):
        WitchDoctor.resolve("Repo2")


@pytest.fixture
def duplicated_interfaces_module():
    """Same file loaded under another import path, like `app.x` vs `src.app.x`."""
    name = "relative_pkg.interfaces"
    spec = importlib.util.spec_from_file_location(name, Path(interfaces.__file__))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(name, None)


def test_resolves_interface_loaded_through_another_import_path(
    duplicated_interfaces_module,
):
    duplicated = duplicated_interfaces_module.IRepo
    assert duplicated is not IRepo

    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()

    @WitchDoctor.injection
    def handler(repo: duplicated):
        return repo.get()

    assert handler() == "repo"
    assert WitchDoctor.resolve(duplicated).get() == "repo"


def test_class_with_same_name_in_unrelated_module_does_not_match():
    WitchDoctor.register(other_interfaces.IRepo, OtherRepo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    with pytest.raises(TypeError, match="Interface was not registered"):
        WitchDoctor.resolve(IRepo)


@pytest.mark.skipif(sys.version_info < (3, 14), reason="PEP 649 lazy annotations")
def test_injects_type_checking_import_with_lazy_annotations():
    from tests.relative_pkg import lazy_services

    WitchDoctor.register(IRepo, Repo, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert lazy_services.lazy_type_checking_only() == "repo"
