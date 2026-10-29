"""Conservative allowances bound to the original immutable capture version."""

LEGACY_VERSION = "local-business-search-run-v1"
VERSION = "local-business-search-run-v2"
PROFILE = "bounded-search-response-v1"
EXA_VERSION = "anonymous-exa-search-run-v1"
EXA_PROFILE = "anonymous-exa-mcp-v1"
PROFILE_LIMITS = {
    "profile": PROFILE,
    "body_limit": 2 << 20,
    "header_limit": 64 << 10,
    "local_limit": 512 << 10,
    "engine_requests": 1,
}


def allowance(engines, *, version=VERSION):
    if type(engines) is not int or not 1 <= engines <= 2:
        raise ValueError("search allowance requires one or two selected engines")
    if version == LEGACY_VERSION:
        return engines * (8 << 20) + (2 << 20)
    if version == VERSION:
        return engines * (3 << 20) + (512 << 10) + 1
    if version == EXA_VERSION and engines == 1:
        return 3 << 20
    raise ValueError("unsupported search capture version")
