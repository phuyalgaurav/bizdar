"""Current research name formatting; historical identity matchers stay unchanged."""

import re
import unicodedata

from bizdar.discovery.identity import name_matches, trading_names


def _words(value):
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value)
    return re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", value)


def research_names(value):
    # The source explicitly declares an operating/trading alias. Insert only
    # the separator omitted after a legal suffix; do not invent brand aliases.
    value = re.sub(r"(?<=\.)((?:o|t)\s*/\s*a)(?=\s)", r" \1", value, flags=re.I)
    return trading_names(value)


def research_name_matches(source, declared):
    return any(name_matches(_words(alias), _words(declared)) for alias in research_names(source))
