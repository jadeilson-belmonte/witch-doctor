import pytest

from tests.lazy_pkg.interfaces import IDownloader, IStore
from witch_doctor import InjectionType, WitchDoctor


class Store(IStore):
    def __init__(self, prefix: str = "saved"):
        self.prefix = prefix

    def save(self) -> str:
        return self.prefix


class Downloader:
    def download(self) -> str:
        return "ccb"


def test_factory_annotated_with_the_implementation():
    def build_store() -> Store:
        return Store("built")

    WitchDoctor.register(IStore, build_store, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IStore).save() == "built"


def test_factory_annotated_with_the_interface():
    def build_downloader() -> IDownloader:
        return Downloader()

    WitchDoctor.register(IDownloader, build_downloader, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IDownloader).download() == "ccb"


def test_factory_receives_args():
    def build_store(prefix: str) -> IStore:
        return Store(prefix)

    WitchDoctor.register(IStore, build_store, InjectionType.FACTORY, args=["arg"])
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IStore).save() == "arg"


def test_factory_receives_injected_dependencies():
    WitchDoctor.register(IDownloader, Downloader, InjectionType.FACTORY)

    @WitchDoctor.injection
    def build_store(downloader: IDownloader) -> IStore:
        return Store(downloader.download())

    WitchDoctor.register(IStore, build_store, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IStore).save() == "ccb"


def test_singleton_factory_is_called_once():
    calls = []

    def build_store() -> IStore:
        calls.append(1)
        return Store()

    WitchDoctor.register(IStore, build_store, InjectionType.SINGLETON)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IStore) is WitchDoctor.resolve(IStore)
    assert calls == [1]


def test_factory_with_string_annotation_matching_the_interface():
    def build_store() -> "interfaces.IStore":  # noqa: F821
        return Store("by name")

    WitchDoctor.register(IStore, build_store, InjectionType.FACTORY)
    WitchDoctor.load_container()
    assert WitchDoctor.resolve(IStore).save() == "by name"


def test_factory_without_return_annotation_is_rejected():
    def build_store():
        return Store()

    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IStore, build_store, InjectionType.FACTORY)
    assert error.value.args == (
        "Factory test_factory_without_return_annotation_is_rejected.<locals>.build_store "
        "must annotate its return type",
    )


@pytest.mark.parametrize("annotation", [Downloader, "IDownloader", int])
def test_factory_returning_another_type_is_rejected(annotation):
    def build_store():
        return Store()

    build_store.__annotations__["return"] = annotation
    with pytest.raises(TypeError) as error:
        WitchDoctor.register(IStore, build_store, InjectionType.FACTORY)
    assert error.value.args == ("Class reference not implements IStore",)
