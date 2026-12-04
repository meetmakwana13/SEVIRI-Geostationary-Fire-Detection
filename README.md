# 🔥 SEVIRI Near-Real-Time Crop Fire Watch

**Catching the stubble fires that MODIS and VIIRS miss: 15-minute geostationary fire alerts, turned into district-level reports automatically every day.**

Python · GeoPandas · Matplotlib · Playwright · GitHub Actions · EUMETSAT SEVIRI

![The polar-orbit blind spot](docs/figures/blind_spot_timeline.png)

---

## Why this exists

India's official crop-fire counts come mostly from **MODIS** and **VIIRS**. These sensors ride on polar-orbiting satellites, which pass over north India at about the same local times every day: around 10:30 and 13:30, plus a night pass near 01:30.

Farmers often burn crop residue in the **early morning** and the **late afternoon and evening**, when no polar satellite is overhead. Those fires never enter the statistics.

**SEVIRI**, on the geostationary Meteosat satellite over the Indian Ocean, scans the same area **every 15 minutes, day and night**. Its pixels are coarse (3–4 km over India), but it never looks away. This project uses SEVIRI fire alerts to answer three questions for Punjab, Haryana, Uttar Pradesh and Madhya Pradesh:

1. **When** in the day do fires burn?
2. **How much** of that burning falls outside the polar-orbit windows?
3. **Where**, district by district, are the hotspots?

| | MODIS / VIIRS (polar) | SEVIRI (geostationary) |
|---|---|---|
| Looks at India | 2–4 times a day | **every 15 minutes, 96 times a day** |
| Pixel size | 375 m – 1 km | 3–4 km over India |
| Strength | Exact location of a fire | **When** fires burn, the full daily cycle |

---

## What the system does

```mermaid
flowchart TB
    subgraph A["① Daily data acquisition (GitHub Actions, no PC needed)"]
        direction LR
        O["08:00 IST<br/>Order workflow<br/>headless browser places<br/>an order for yesterday"] --> W["EUMETSAT prepares<br/>the order (~1 h)"]
        W --> F["09:30 IST, then every 3 h<br/>Fetch workflow<br/>download .tar → extract .NAT → ZIP"]
    end
    subgraph B["② Analysis (seviri_firewatch package)"]
        direction LR
        P["Parse CAP files<br/>scan time + fire pixels"] --> J["Spatial join<br/>fire → state, district"]
        J --> T["Diurnal profile<br/>blind-spot share<br/>event de-duplication"]
    end
    subgraph C["③ Outputs"]
        direction LR
        X["Excel report<br/>4 sheets"]
        G["Charts and maps<br/>PNG"]
        V["CSV + GeoJSON<br/>for QGIS / dashboards"]
    end
    F --> P
    T --> X
    T --> G
    T --> V
```

### ① Automated daily acquisition

The fire product (**Active Fire Monitoring (CAP) – MSG – Indian Ocean**, collection `EO:EUM:DAT:MSG:FIRC-IODC`) is **not** in EUMETSAT's Data Store API. It can only be ordered by hand through the EUMETSAT archive website, which meant someone had to log in, fill a form and download files every morning.

I automated that end to end on **GitHub Actions**, so it runs in the cloud on a schedule:

| Step | When | What happens |
|---|---|---|
| **Order** ([`automation/cloud_order.py`](automation/cloud_order.py)) | 08:00 IST (backups at 10:00 and 13:00) | A headless **Playwright** browser logs in, enters the date window, clicks *Apply*, **checks that more than 0 products are selected** (it never places an empty order), checks out and records the order ID. |
| **Fetch** ([`automation/cloud_fetch.py`](automation/cloud_fetch.py)) | 09:30 IST, then every 3 hours | For each pending order: delivered yet? If yes, download the `.tar`, extract the `.NAT` files, zip them and publish (GitHub artifact, optional Google Drive via rclone, optional Telegram message). If not, try again in 3 h; give up after 7 days. |

**Design details that make it reliable**

- **Time window with buffers.** One IST day runs from 18:30 UTC the day before to 18:30 UTC. Each order adds 2 hours on both sides (16:30 → 20:30 UTC, up to 113 scans), so consecutive days overlap and no scan is lost.
- **No duplicate orders.** Three timers fire each morning in case GitHub delays one; `ordered_days.txt` makes the later runs stop.
- **Input checks.** Manual runs (from the GitHub app on a phone) validate the dates: both fields filled, correct format, end after start, not in the future, at most 2 months.
- **Screenshots on failure.** Every stage saves a screenshot, so if EUMETSAT changes its website, the failing step is visible in the run's artifacts.
- **Secrets stay secret.** EUMETSAT credentials live in GitHub *Secrets*, never in the code or logs.

### ② Analysis

| Module | Job |
|---|---|
| [`cap_parser.py`](seviri_firewatch/cap_parser.py) | Reads each `.NAT` file (CAP XML): `<effective>` = scan time in UTC, each `<circle>` = one fire pixel (lat, lon). Converts to IST. Skips corrupt files instead of crashing a season-long run. |
| [`analysis.py`](seviri_firewatch/analysis.py) | Spatial join of fire points to district polygons (GeoPandas); 30-minute diurnal profile; per-state summary; **share of detections outside the polar-orbit windows**; rough **unique-event estimate**. |
| [`plots.py`](seviri_firewatch/plots.py) | Diurnal chart with the overpass windows shaded, daily stacked timeline, district hotspot choropleth, fire-point map coloured by time of day. |
| [`report.py`](seviri_firewatch/report.py) | Excel report for non-programmers, with readable column widths and frozen headers. |

**Why de-duplicate?** A fire burning for 2 hours appears in about 8 consecutive SEVIRI scans. Counting alerts measures *fire activity*; counting events estimates *how many fires*. The pipeline reports both: detections within 5 km and 60 minutes of an earlier kept detection count as the same event (both limits set in `config.yaml`).

### ③ Outputs

| File | What it is |
|---|---|
| `fire_report.xlsx` | `State_Summary` (detections, estimated unique events, peak half-hour, earliest and latest detection, % outside polar windows) · `District_Totals` · `District_Daily` · `Diurnal_30min` |
| `diurnal_share.png`, `diurnal_count.png` | When fires burn, with MODIS/VIIRS windows shaded |
| `daily_timeline.png` | Detections per day, stacked by state |
| `district_hotspots.png` | District choropleth, top 8 districts labelled |
| `fire_points_by_hour.png` | Every detection on the map, coloured by hour of day |
| `fire_detections.csv`, `fire_detections.geojson` | One row per detection with state and district, for QGIS or a web dashboard |

<!--
  Season results: add your own output figures here, e.g.
  ![Diurnal cycle, Kharif 2026](docs/figures/diurnal_share.png)
  ![District hotspots, Kharif 2026](docs/figures/district_hotspots.png)
-->

---

## Run it

```bash
git clone https://github.com/meetmakwana13/SEVIRI-Geostationary-Fire-Detection.git
cd SEVIRI-Geostationary-Fire-Detection
pip install -r requirements.txt

# 1. Put .NAT files in data/NAT/ and a district boundary file at data/districts.gpkg
# 2. Edit config.yaml (column names, states, dates)
python -m seviri_firewatch --config config.yaml

# or override on the command line
python -m seviri_firewatch --config config.yaml --nat path/to/NAT --start 2026-10-01 --end 2026-11-30
```

All settings live in [`config.yaml`](config.yaml): input folders, boundary file and column names, state codes and names, date range, polar-overpass windows and de-duplication limits. No code edits are needed for a new region or season.

### Setting up the daily automation

1. Create a free EUMETSAT account at https://user.eumetsat.int/register.
2. Fork this repository and **keep your fork private** (run logs contain order IDs).
3. In *Settings → Secrets and variables → Actions*, add:

| Secret | Required | Value |
|---|---|---|
| `EUMETSAT_USER`, `EUMETSAT_PASS` | yes | EUMETSAT login |
| `RCLONE_CONF`, `RCLONE_DEST` | no | rclone config and destination, to copy ZIPs to Google Drive |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | no | to get "order placed" and "order delivered" messages on your phone |

4. In `.github/workflows/order.yml` and `fetch.yml`, uncomment the `schedule:` block (it is off in this public copy so nothing runs without credentials). The workflows then run on their own. To order a custom range, open *Actions → Order fire data → Run workflow* and enter FROM and TO in UTC (`DD/MM/YYYY hh:mm:ss`).

### Tests

```bash
pytest -q
```

---

## Repository layout

```
├── seviri_firewatch/          # analysis package
│   ├── cap_parser.py          # .NAT / CAP reader
│   ├── analysis.py            # spatial join, diurnal profile, blind-spot share, de-duplication
│   ├── plots.py               # charts and maps
│   ├── report.py              # Excel writer
│   └── cli.py                 # python -m seviri_firewatch
├── automation/                # daily ordering and fetching (runs on GitHub Actions)
│   ├── order_fire_cap_browser.py
│   ├── cloud_order.py
│   └── cloud_fetch.py
├── .github/workflows/         # order.yml (08:00 IST), fetch.yml (09:30 IST + every 3 h)
├── legacy/                    # first single-script versions, kept for reference
├── tests/                     # parser tests on a small synthetic CAP file
├── docs/figures/
└── config.yaml
```

## Limitations

| Limitation | What it means |
|---|---|
| Coarse pixels (3–4 km over India) | Small or short fires can be missed; locations are approximate. |
| Clouds | Fires under thick cloud are not detected. |
| Approximate overpass windows | Real MODIS/VIIRS overpass times shift by about ±15 min with date and latitude. |
| De-duplication is a heuristic | The 5 km / 60 min rule estimates unique events; it is not exact. |
| Website automation | If EUMETSAT redesigns its ordering pages, button texts in `order_fire_cap_browser.py` need updating. The failure screenshot shows which. |

## Data and references

- EUMETSAT, *Active Fire Monitoring (CAP) – MSG – Indian Ocean*, `EO:EUM:DAT:MSG:FIRC-IODC`, via the EUMETSAT Data Centre.
- Justice, C. O. et al. (2002). The MODIS fire products. *Remote Sensing of Environment* 83, 244–262.
- Wooster, M. J. et al. (2015). LSA SAF Meteosat FRP products. *Atmospheric Chemistry and Physics* 15, 13217–13239.

## License

MIT

---
**Author:** Meetkumar Makwana · Geospatial data scientist · [GitHub](https://github.com/meetmakwana13) · [LinkedIn](https://linkedin.com/in/meetkumar-makwana)
