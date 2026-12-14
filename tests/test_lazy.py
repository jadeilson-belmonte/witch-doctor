import sys

import pytest

from tests.lazy_pkg import broken_registrations, registrations
from tests.lazy_pkg.handler import Downloader, NotADownloader
from tests.lazy_pkg.interfaces import IDownloader
from witch_doctor import CURRENT, InjectionType, WitchDoctor

HANDLER = "tests.lazy_pkg.handler"


@pytest.fixture(autouse=True)
def forget_handler_module():
    sys.modules.pop(HANDLER, None)
    yield
    sys.modules.pop(HANDLER, None)


def test_lazy_registration_imports_only_on_first_resolution():
    registrations.relative()
    WitchDoctor.load_container()
    assert HANDLER not in sys.modules

    downloader = WitchDoctor.resolve(IDownloader)

    assert HANDLER in sys.modules
    assert downloader.download() == "ccb"


def test_lazy_registration_is_resolved_by_injection():
    registrations.relative()
    WitchDoctor.load_container()

    @WitchDoctor.injection
    def run(downloader: IDownloader):
        return downloader.download()

    assert HANDLER not in sys.modules
    assert run() == "ccb"


def test_lazy_registration_with_absolute_import_and_alias():
    registrations.absolute_with_alias()
    WitchDoctor.load_container()
    assert HANDLER not in sys.modules
    assert WitchDoctor.resolve(IDownloader).download() == "ccb"


def test_lazy_singleton_returns_the_same_instance():
    registrations.relative(InjectionType.SINGLETON)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IDownloader) is WitchDoctor.resolve(IDownloader)


def test_lazy_class_is_cached_for_every_container_it_was_loaded_into():
    registrations.relative()
    WitchDoctor.load_container()
    WitchDoctor.resolve(IDownloader)
    loaded = WitchDoctor._injection_map[CURRENT][IDownloader]["cls"]

    assert loaded.__name__ == "Downloader"
    assert (
        WitchDoctor.resolve(IDownloader, container_name="_default").download() == "ccb"
    )


def test_lazy_validation_runs_on_first_resolution():
    registrations.not_implemented()  # does not raise: nothing was imported yet
    WitchDoctor.load_container()
    with pytest.raises(TypeError) as error:
        WitchDoctor.resolve(IDownloader)
    assert error.value.args == ("Class reference not implements IDownloader",)


def test_lazy_import_error_points_to_the_import_statement():
    broken_registrations.missing_module()
    WitchDoctor.load_container()
    with pytest.raises(ImportError) as error:
        WitchDoctor.resolve(IDownloader)
    message = str(error.value)
    assert "broken_registrations.py:9:" in message
    assert "`from .moved_away import Downloader` failed" in message


def test_lazy_missing_attribute_points_to_the_import_statement():
    broken_registrations.missing_attribute()
    WitchDoctor.load_container()
    with pytest.raises(ImportError) as error:
        WitchDoctor.resolve(IDownloader)
    assert "broken_registrations.py:8:" in str(error.value)
    assert "`from .handler import Missing` failed" in str(error.value)


def test_lazy_name_without_import_statement_fails_on_registration():
    with pytest.raises(TypeError) as error:
        broken_registrations.never_imported()
    assert "needs a `from ... import Nowhere` statement" in str(error.value)


def test_lazy_name_imported_from_two_places_fails_on_registration():
    with pytest.raises(TypeError) as error:
        broken_registrations.imported_twice()
    assert "'Twice' is imported from more than one place (lines 10, 11)" in str(
        error.value
    )


def test_lambda_of_a_name_imported_at_runtime_is_a_regular_registration():
    WitchDoctor.register(IDownloader, lambda: Downloader, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor._injection_map[CURRENT][IDownloader]["cls"] is Downloader

    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IDownloader, lambda: NotADownloader, InjectionType.FACTORY)
    assert error.value.args == ("Class reference not implements IDownloader",)


def test_lambda_that_does_more_than_read_a_name_is_not_lazy():
    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IDownloader, lambda: Downloader(), InjectionType.FACTORY)
    assert str(error.value).endswith(
        "<lambda> must annotate its return type "
        "(a lambda only registers lazily as `lambda: Name`)"
    )
