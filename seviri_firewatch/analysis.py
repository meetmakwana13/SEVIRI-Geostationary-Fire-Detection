"""Turn parsed scans into tables: fire points with district, diurnal profile,
per-state summary and the share of detections in the polar-orbit blind spot."""
from __future__ import annotations

from datetime import date, time

import geopandas as gpd
import numpy as np
import pandas as pd

from .cap_parser import Scan

SLOT = "30min"


def scans_to_points(scans: list[Scan]) -> gpd.GeoDataFrame:
    """One row per fire detection (lat, lon, scan time in UTC and IST)."""
    rows = []
    for s in scans:
        for lat, lon in zip(s.lats, s.lons):
            rows.append((s.utc, s.ist, lat, lon))
    df = pd.DataFrame(rows, columns=["utc", "ist", "lat", "lon"])
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs="EPSG:4326")


def attach_districts(points: gpd.GeoDataFrame, districts: gpd.GeoDataFrame,
                     state_col: str, district_col: str, states: list[str] | None = None):
    """Spatial join: keep fires that fall inside a district polygon."""
    d = districts.to_crs("EPSG:4326")[[state_col, district_col, "geometry"]]
    if states:
        d = d[d[state_col].isin(states)]
    out = gpd.sjoin(points, d, how="inner", predicate="within").drop(columns="index_right")
    out = out.rename(columns={state_col: "state", district_col: "district"})
    out["ist_date"] = out["ist"].dt.date
    out["slot"] = out["ist"].dt.floor(SLOT).dt.time
    return out


def filter_dates(fires: pd.DataFrame, start: date | None, end: date | None) -> pd.DataFrame:
    m = pd.Series(True, index=fires.index)
    if start:
        m &= fires["ist_date"] >= start
    if end:
        m &= fires["ist_date"] <= end
    return fires[m]


def in_windows(t: time, windows: list[tuple[time, time]]) -> bool:
    return any(a <= t <= b for a, b in windows)


def diurnal_profile(fires: pd.DataFrame) -> pd.DataFrame:
    """Detections per 30-minute IST slot (rows) and state (columns), all 48 slots present."""
    slots = pd.date_range("2000-01-01", periods=48, freq=SLOT).time
    tab = fires.pivot_table(index="slot", columns="state", values="lat", aggfunc="count", fill_value=0)
    return tab.reindex(slots, fill_value=0)


def state_summary(fires: pd.DataFrame, polar_windows: list[tuple[time, time]]) -> pd.DataFrame:
    rows = []
    for state, g in fires.groupby("state"):
        prof = g.groupby("slot").size()
        seen = g["ist"].dt.time.map(lambda t: in_windows(t, polar_windows))
        rows.append({
            "state": state,
            "detections": len(g),
            "days_with_fire": g["ist_date"].nunique(),
            "peak_slot_ist": prof.idxmax().strftime("%H:%M"),
            "earliest_ist": g["ist"].dt.time.min().strftime("%H:%M"),
            "latest_ist": g["ist"].dt.time.max().strftime("%H:%M"),
            "share_outside_polar_windows_%": round(100 * (1 - seen.mean()), 1),
        })
    return pd.DataFrame(rows).sort_values("detections", ascending=False)


def district_daily(fires: pd.DataFrame) -> pd.DataFrame:
    return (fires.groupby(["state", "district", "ist_date"]).size()
            .rename("detections").reset_index()
            .sort_values(["ist_date", "detections"], ascending=[True, False]))


def district_totals(fires: pd.DataFrame) -> pd.DataFrame:
    g = fires.groupby(["state", "district"])
    out = g.size().rename("detections").to_frame()
    out["active_days"] = g["ist_date"].nunique()
    out["peak_slot_ist"] = g["slot"].agg(lambda s: s.value_counts().idxmax().strftime("%H:%M"))
    return out.reset_index().sort_values("detections", ascending=False)


def dedupe_events(fires: pd.DataFrame, km: float = 5.0, minutes: int = 60) -> pd.DataFrame:
    """Rough unique-event estimate: a fire burning for 2 h is seen ~8 times.
    Detections within `km` and `minutes` of an earlier kept detection are
    treated as the same event (greedy, time-ordered)."""
    f = fires.sort_values("utc").reset_index(drop=True)
    kept_t, kept_xy, keep = [], [], np.zeros(len(f), bool)
    lat0 = np.deg2rad(f["lat"].mean()) if len(f) else 0.0
    xy = np.c_[f["lon"].to_numpy() * 111.32 * np.cos(lat0), f["lat"].to_numpy() * 110.57]
    t = f["utc"].astype("int64").to_numpy() // 60_000_000_000  # minutes
    start = 0
    for i in range(len(f)):
        while start < len(kept_t) and t[i] - kept_t[start] > minutes:
            start += 1
        recent = np.array(kept_xy[start:]) if start < len(kept_xy) else None
        if recent is None or len(recent) == 0 or np.min(np.hypot(*(recent - xy[i]).T)) > km:
            keep[i] = True
            kept_t.append(t[i]); kept_xy.append(xy[i])
    return f[keep]
