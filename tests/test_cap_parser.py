"""The sample file is synthetic (hand-written in the CAP format) and exists only for tests."""
from pathlib import Path

from seviri_firewatch.cap_parser import parse_cap

SAMPLE = Path(__file__).parent / "data" / "sample_scan.NAT"


def test_parse_time_and_points():
    s = parse_cap(SAMPLE)
    assert s.utc.isoformat() == "2026-11-05T00:00:00+00:00"
    assert s.ist.strftime("%Y-%m-%d %H:%M") == "2026-11-05 05:30"
    assert s.n_fires == 3
    assert (s.lats[0], s.lons[0]) == (30.912, 75.854)
    assert s.lats[2] < 0  # southern hemisphere point parsed with its sign


def test_file_without_time_is_skipped(tmp_path):
    p = tmp_path / "empty.NAT"
    p.write_text("<alert></alert>")
    assert parse_cap(p) is None
