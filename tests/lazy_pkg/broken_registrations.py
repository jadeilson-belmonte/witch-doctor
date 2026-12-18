from typing import TYPE_CHECKING

from witch_doctor import InjectionType, WitchDoctor

from .interfaces import IDownloader

if TYPE_CHECKING:
    from .handler import Missing
    from .moved_away import Downloader
    from .handler import Downloader as Twice  # noqa: F811
    from .other_handler import Downloader as Twice  # noqa: F811


def missing_module():
    WitchDoctor.register(IDownloader, lambda: Downloader, InjectionType.FACTORY)


def missing_attribute():
    WitchDoctor.register(IDownloader, lambda: Missing, InjectionType.FACTORY)


def never_imported():
    WitchDoctor.register(IDownloader, lambda: Nowhere, InjectionType.FACTORY)  # noqa: F821


def imported_twice():
    WitchDoctor.register(IDownloader, lambda: Twice, InjectionType.FACTORY)
