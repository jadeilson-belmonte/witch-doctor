# Imported only on the first resolution of a lazy registration.
class Downloader:
    def download(self) -> str:
        return "ccb"


class NotADownloader:
    def upload(self) -> str:
        return "nope"


class CountingDownloader:
    created = 0

    def __init__(self) -> None:
        CountingDownloader.created += 1

    def download(self) -> str:
        return "ccb"
