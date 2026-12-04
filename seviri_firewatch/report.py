"""Excel report: one sheet per table, ready to share with non-programmers."""
from pathlib import Path

import pandas as pd


def write_excel(path: Path, sheets: dict[str, pd.DataFrame]):
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        for name, df in sheets.items():
            df = df.copy()
            for c in df.columns:
                if pd.api.types.is_datetime64tz_dtype(df[c]):
                    df[c] = df[c].dt.tz_localize(None)
            df.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            for i, c in enumerate(df.columns):
                width = max(len(str(c)), *(len(str(v)) for v in df[c].head(200))) + 2
                ws.set_column(i, i, min(width, 40))
            ws.freeze_panes(1, 0)
