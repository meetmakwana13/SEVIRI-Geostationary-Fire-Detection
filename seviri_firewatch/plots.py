"""Figures: diurnal cycle with polar-orbit overpass windows, daily timeline,
district choropleth and fire-point map."""
from __future__ import annotations

from datetime import time
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import Patch
from matplotlib.ticker import PercentFormatter

plt.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False,
                     "axes.spines.right": False, "axes.titleweight": "bold",
                     "axes.titlesize": 14, "axes.labelsize": 11})

PALETTE = ["#d1495b", "#00798c", "#edae49", "#30638e", "#6a4c93", "#8ac926"]
OVERPASSES = [("VIIRS night\n01:30", time(1, 30)), ("MODIS Terra\n10:30", time(10, 30)),
              ("MODIS Aqua / VIIRS\n13:30", time(13, 30))]


def _slot_index(t: time) -> float:
    return t.hour * 2 + t.minute / 30


def _shade_polar(ax, windows):
    for a, b in windows:
        ax.axvspan(_slot_index(a) - 0.5, _slot_index(b) + 0.5, color="#9aa5b1", alpha=0.18, lw=0, zorder=0)
    ymax = ax.get_ylim()[1]
    for label, t in OVERPASSES:
        x = _slot_index(t)
        ax.axvline(x, color="#334", ls="--", lw=1, alpha=0.7)
        ax.text(x + 0.3, ymax * 0.97, label, va="top", fontsize=8.5, color="#334")


def diurnal(profile: pd.DataFrame, names: dict, windows, out: Path, percent=True):
    """profile: 48 half-hour rows x state columns."""
    fig, ax = plt.subplots(figsize=(14, 5.5))
    x = range(len(profile))
    for i, state in enumerate(profile.columns):
        y = profile[state]
        if percent:
            if y.sum() == 0:
                continue
            y = 100 * y / y.sum()
        ax.plot(x, y.values, lw=2.4, marker="o", ms=3, color=PALETTE[i % len(PALETTE)],
                label=names.get(state, state))
    ax.set_xticks(list(x)[::2])
    ax.set_xticklabels([t.strftime("%H:%M") for t in profile.index][::2], rotation=90)
    ax.set_xlim(-0.5, len(profile) - 0.5)
    ax.set_xlabel("Time of day (IST, 30-minute slots)")
    ax.set_ylabel("Share of the day's detections" if percent else "Detections")
    if percent:
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=1))
    _shade_polar(ax, windows)
    handles, labels = ax.get_legend_handles_labels()
    handles.append(Patch(color="#9aa5b1", alpha=0.35)); labels.append("Polar-orbit overpass windows")
    ax.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.28), frameon=False, ncol=len(labels))
    ax.set_title("When do crop fires burn? Diurnal cycle seen by SEVIRI every 15 minutes")
    fig.tight_layout(); fig.savefig(out, dpi=180); plt.close(fig)


def daily_timeline(fires: pd.DataFrame, names: dict, out: Path):
    tab = fires.groupby(["ist_date", "state"]).size().unstack(fill_value=0)
    fig, ax = plt.subplots(figsize=(14, 4.8))
    bottom = None
    for i, s in enumerate(tab.columns):
        ax.bar(pd.to_datetime(tab.index), tab[s], bottom=bottom, width=0.85,
               color=PALETTE[i % len(PALETTE)], label=names.get(s, s))
        bottom = tab[s] if bottom is None else bottom + tab[s]
    ax.set_ylabel("Fire detections per day")
    ax.set_title("Daily fire detections by state")
    ax.legend(frameon=False, ncol=4)
    fig.autofmt_xdate(); fig.tight_layout(); fig.savefig(out, dpi=180); plt.close(fig)


def district_choropleth(districts: gpd.GeoDataFrame, totals: pd.DataFrame, state_col: str,
                        district_col: str, states: list[str], out: Path):
    d = districts.to_crs("EPSG:4326")
    d = d[d[state_col].isin(states)].merge(
        totals.rename(columns={"state": state_col, "district": district_col}),
        on=[state_col, district_col], how="left")
    d["detections"] = d["detections"].fillna(0)
    fig, ax = plt.subplots(figsize=(10, 10))
    d.plot(column="detections", cmap="YlOrRd", scheme="NaturalBreaks", k=6, legend=True,
           edgecolor="#bbb", linewidth=0.3, ax=ax,
           legend_kwds={"title": "Detections", "loc": "upper left", "bbox_to_anchor": (1.0, 1.0), "frameon": False, "fmt": "{:.0f}"})
    d.dissolve(by=state_col).boundary.plot(ax=ax, color="#222", lw=1.1)
    for _, r in d.nlargest(8, "detections").iterrows():
        c = r.geometry.representative_point()
        ax.annotate(r[district_col], (c.x, c.y), fontsize=8, ha="center",
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.75))
    ax.set_axis_off()
    ax.set_title("Fire hotspots by district (top 8 labelled)")
    fig.tight_layout(); fig.savefig(out, dpi=200); plt.close(fig)


def point_map(fires: gpd.GeoDataFrame, districts: gpd.GeoDataFrame, state_col: str,
              states: list[str], names: dict, out: Path):
    d = districts.to_crs("EPSG:4326")
    d = d[d[state_col].isin(states)]
    fig, ax = plt.subplots(figsize=(10, 10))
    d.plot(ax=ax, color="#f7f7f5", edgecolor="#c8c8c8", lw=0.3)
    d.dissolve(by=state_col).boundary.plot(ax=ax, color="#222", lw=1)
    hours = fires["ist"].dt.hour + fires["ist"].dt.minute / 60
    sc = ax.scatter(fires.geometry.x, fires.geometry.y, c=hours, cmap="twilight_shifted",
                    vmin=0, vmax=24, s=6, alpha=0.7, lw=0)
    cb = fig.colorbar(sc, ax=ax, shrink=0.55, pad=0.01)
    cb.set_label("Detection time (IST hour)")
    cb.set_ticks([0, 3, 6, 9, 12, 15, 18, 21, 24])
    ax.set_axis_off()
    ax.set_title(f"{len(fires):,} SEVIRI fire detections, coloured by time of day")
    fig.tight_layout(); fig.savefig(out, dpi=200); plt.close(fig)
