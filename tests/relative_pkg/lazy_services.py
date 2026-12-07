# Python >= 3.14 only: annotations are lazy (PEP 649) without the __future__ import.
from typing import TYPE_CHECKING

from witch_doctor import WitchDoctor

if TYPE_CHECKING:
    from .interfaces import IRepo


@WitchDoctor.injection
def lazy_type_checking_only(repo: IRepo):
    return repo.get()
