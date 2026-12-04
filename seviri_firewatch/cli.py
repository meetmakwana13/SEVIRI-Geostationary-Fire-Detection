"""Command line entry point.

    python -m seviri_firewatch --config config.yaml
    python -m seviri_firewatch --config config.yaml --nat path/to/NAT --start 2026-10-01 --end 2026-11-30
"""
from __future__ import annotations

import argparse
from datetime import date, time
from pathlib import Path

import geopandas as gpd
import yaml

from . import analysis as A
from . import plots as P
from .cap_parser import iter_scans
from .report import write_excel


def _t(s: str) -> time:
    h, m = map(int, s.split(":"))
    return time(h, m)


def main(argv=None):
    ap = argparse.ArgumentParser(description="SEVIRI fire alerts -> district tables, charts and Excel")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--nat", help="folder with .NAT files (overrides config)")
    ap.add_argument("--out", help="output folder (overrides config)")
    ap.add_argument("--start", help="first IST date, YYYY-MM-DD")
    ap.add_argument("--end", help="last IST date, YYYY-MM-DD")
    a = ap.parse_args(argv)

    cfg = yaml.safe_load(Path(a.config).read_text())
    nat = Path(a.nat or cfg["input"]["nat_folder"])
    out = Path(a.out or cfg["output"]["folder"]); out.mkdir(parents=True, exist_ok=True)
    b = cfg["boundaries"]
    states = list(cfg["states"].keys())
    names = cfg["states"]
    windows = [(_t(x), _t(y)) for x, y in cfg["polar_overpass_windows_ist"]]
    start = date.fromisoformat(a.start or str(cfg["period"]["start"])) if (a.start or cfg["period"].get("start")) else None
    end = date.fromisoformat(a.end or str(cfg["period"]["end"])) if (a.end or cfg["period"].get("end")) else None

    scans = list(iter_scans(nat, cfg["input"].get("pattern", "*.NAT")))
    print(f"Scans read: {len(scans):,}")
    districts = gpd.read_file(b["path"])
    fires = A.attach_districts(A.scans_to_points(scans), districts, b["state_col"], b["district_col"], states)
    fires = A.filter_dates(fires, start, end)
    print(f"Fire detections inside the selected states and dates: {len(fires):,}")
    if fires.empty:
        return

    events = A.dedupe_events(fires, **cfg.get("dedupe", {}))
    summary = A.state_summary(fires, windows)
    summary["unique_events_est"] = summary["state"].map(events.groupby("state").size())
    profile = A.diurnal_profile(fires)
    totals = A.district_totals(fires)

    P.diurnal(profile, names, windows, out / "diurnal_share.png", percent=True)
    P.diurnal(profile, names, windows, out / "diurnal_count.png", percent=False)
    P.daily_timeline(fires, names, out / "daily_timeline.png")
    P.district_choropleth(districts, totals, b["state_col"], b["district_col"], states, out / "district_hotspots.png")
    P.point_map(fires, districts, b["state_col"], states, names, out / "fire_points_by_hour.png")

    write_excel(out / "fire_report.xlsx", {
        "State_Summary": summary,
        "District_Totals": totals,
        "District_Daily": A.district_daily(fires),
        "Diurnal_30min": profile.reset_index(names="slot_ist"),
    })
    fires.drop(columns="geometry").to_csv(out / "fire_detections.csv", index=False)
    fires[["utc", "ist", "state", "district", "geometry"]].assign(
        utc=lambda d: d.utc.astype(str), ist=lambda d: d.ist.astype(str)
    ).to_file(out / "fire_detections.geojson", driver="GeoJSON")
    print(summary.to_string(index=False))
    print(f"Outputs written to {out.resolve()}")


if __name__ == "__main__":
    main()
