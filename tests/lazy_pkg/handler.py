# Imported only on the first resolution of a lazy registration.
class Downloader:
    def download(self) -> str:
        return "ccb"


class NotADownloader:
    def upload(self) -> str:
        return "nope"
