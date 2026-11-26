from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def _check(name: str) -> str:
    if not is_valid_timezone(name):
        raise ValueError(f"'{name}' is not a valid IANA timezone")
    return name


Timezone = Annotated[str, AfterValidator(_check)]
