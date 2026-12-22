"""Phone-number normalisation to E.164 (+<country code><national number>, at most 15 digits).

Deliberately small and dependency-free: it normalises the shape only. It does not check national numbering plans, so it cannot
say whether a number is in service; the identity resolver decides whether a number belongs to a patient.
"""
import os
import re

_SEPARATORS = re.compile(r"[\s\-(). ]")
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


class InvalidPhone(ValueError):
    """The input cannot be read as a phone number."""


def default_country_code(env=None) -> str:
    cc = ((env if env is not None else os.environ).get("ASKNONE_DEFAULT_COUNTRY_CODE") or "91").strip().lstrip("+")
    if not re.fullmatch(r"[1-9]\d{0,2}", cc):
        raise InvalidPhone("ASKNONE_DEFAULT_COUNTRY_CODE must be 1-3 digits")
    return cc


def normalise_phone(raw, country_code: str = None) -> str:
    """'+91 98765-43210', '0091 9876543210', '09876543210' and '9876543210' (default country 91) -> '+919876543210'."""
    if raw is None:
        raise InvalidPhone("empty")
    s = _SEPARATORS.sub("", str(raw).strip())
    if not s:
        raise InvalidPhone("empty")
    cc = country_code if country_code is not None else default_country_code()
    if s.startswith("00"):
        s = "+" + s[2:]
    if not s.startswith("+"):
        if not s.isdigit():
            raise InvalidPhone("not a number")
        if len(s) == 11 and s.startswith("0"):          # national trunk prefix
            s = s[1:]
        if len(s) == 10:
            s = "+" + cc + s
        elif s.startswith(cc) and len(s) == len(cc) + 10:
            s = "+" + s
        else:
            raise InvalidPhone("add the country code")
    if not _E164.match(s):
        raise InvalidPhone("not an E.164 number")
    return s


def mask_phone(phone: str) -> str:
    """For audit records and screens: keep the country code and the last two digits only."""
    if not phone or len(phone) < 6:
        return "•••"
    return phone[:3] + "•" * (len(phone) - 5) + phone[-2:]
