"""Read EUMETSAT Active Fire Monitoring (CAP) files.

Each .NAT file is one 15-minute SEVIRI scan, written in the Common Alerting
Protocol (CAP) XML format:
    <effective>2026-11-05T00:00:00Z</effective>   scan time, UTC
    <circle>30.912,75.854 2.0</circle>            one fire pixel: lat,lon radius_km
A file exists only for scans with at least one detection.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
_EFFECTIVE = re.compile(rb"<effective>(.*?)</effective>")
_CIRCLE = re.compile(rb"<circle>\s*([-\d.]+)\s*,\s*([-\d.]+)(?:\s+[-\d.]+)?\s*</circle>")


@dataclass
class Scan:
    path: Path
    utc: datetime
    lats: list[float] = field(default_factory=list)
    lons: list[float] = field(default_factory=list)

    @property
    def ist(self) -> datetime:
        return self.utc.astimezone(IST)

    @property
    def n_fires(self) -> int:
        return len(self.lats)


def parse_cap(path: str | Path) -> Scan | None:
    """Parse one CAP/.NAT file. Returns None if it has no <effective> time."""
    path = Path(path)
    raw = path.read_bytes()
    m = _EFFECTIVE.search(raw)
    if not m:
        return None
    utc = datetime.fromisoformat(m.group(1).decode().strip().replace("Z", "+00:00"))
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=timezone.utc)
    pts = [(float(a), float(b)) for a, b in _CIRCLE.findall(raw)]
    return Scan(path=path, utc=utc, lats=[p[0] for p in pts], lons=[p[1] for p in pts])


def iter_scans(folder: str | Path, pattern: str = "*.NAT"):
    """Yield parsed scans from a folder (recursively), skipping unreadable files."""
    for p in sorted(Path(folder).rglob(pattern)):
        try:
            scan = parse_cap(p)
        except Exception as e:  # a corrupt file must not stop a season-long run
            print(f"skip {p.name}: {e}")
            continue
        if scan is not None:
            yield scan
