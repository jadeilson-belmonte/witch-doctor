from typing import TYPE_CHECKING

from witch_doctor import InjectionType, WitchDoctor

from .interfaces import IDownloader

if TYPE_CHECKING:
    from tests.lazy_pkg.handler import Downloader as AbsoluteDownloader

    from .handler import CountingDownloader, Downloader, NotADownloader


def relative(injection_type=InjectionType.FACTORY):
    WitchDoctor.register(IDownloader, lambda: Downloader, injection_type)


def absolute_with_alias():
    WitchDoctor.register(IDownloader, lambda: AbsoluteDownloader, InjectionType.FACTORY)


def not_implemented():
    WitchDoctor.register(IDownloader, lambda: NotADownloader, InjectionType.FACTORY)


def counting(injection_type=InjectionType.FACTORY):
    WitchDoctor.register(IDownloader, lambda: CountingDownloader, injection_type)
