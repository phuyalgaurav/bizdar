"""No provider transport: exact buffers and immutable capture allowance versions."""

import importlib.util

import pytest

from bizdar.platform.search_limits import LEGACY_VERSION, VERSION, allowance
from tests.support.paths import ROOT

spec = importlib.util.spec_from_file_location(
    "bounded_search", ROOT / "infra/searxng/bounded_search.py"
)
bounded = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bounded)


@pytest.mark.parametrize("kind", [bounded.BoundedBuffer, bounded.HeaderBuffer])
def test_buffer_rejects_overflow_before_partial_write(kind):
    buffer = kind()
    buffer.write(b"x" * (buffer.limit - 1))
    before = buffer.getvalue()
    with pytest.raises(ValueError):
        buffer.write(b"yz")
    assert buffer.getvalue() == before
    assert buffer.write(b"x") == 1
    with pytest.raises(ValueError):
        buffer.write(b"x")


@pytest.mark.parametrize("engines", [1, 2])
def test_original_allowance_is_preserved_by_capture_version(engines):
    assert allowance(engines, version=LEGACY_VERSION) == engines * (8 << 20) + (2 << 20)
    assert allowance(engines, version=VERSION) == engines * (3 << 20) + (512 << 10) + 1
    assert allowance(engines) < allowance(engines, version=LEGACY_VERSION)


@pytest.mark.parametrize("count", [0, 3, True, "2"])
def test_unbounded_engine_counts_cannot_select_an_allowance(count):
    with pytest.raises(ValueError):
        allowance(count)


def test_unknown_capture_version_cannot_select_an_allowance():
    with pytest.raises(ValueError):
        allowance(2, version="unreviewed")


def test_native_anonymous_exa_allowance_cannot_be_used_for_fanout():
    from bizdar.platform.search_limits import EXA_VERSION

    assert allowance(1, version=EXA_VERSION) == 3 << 20
    with pytest.raises(ValueError):
        allowance(2, version=EXA_VERSION)
