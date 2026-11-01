"""Solar-cycle forecast handling, including the post-2030 analogue policy."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import re


def forecast_for_dates(dates, swpc_rows, *, rad_dates=(), rad_solar=(), record_min=0., record_max=0.):
    """Map monthly SWPC values to dates; use an explicitly labelled 11-year analogue later."""
    by_month = {str(r["time-tag"]): r for r in swpc_rows}
    history = {str(d)[:7]: float(v) for d, v in zip(rad_dates, rad_solar)
               if v is not None and float(v) == float(v)}
    out = []
    for d in dates:
        d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        month = d.strftime("%Y-%m")
        if month in by_month:
            r = by_month[month]
            out.append({"date": d.isoformat(), "solar_index": float(r["predicted_ssn"]),
                        "low": float(r.get("low75_ssn", r.get("low_ssn", r["predicted_ssn"]))),
                        "high": float(r.get("high75_ssn", r.get("high_ssn", r["predicted_ssn"]))),
                        "label": "forecast", "source": "NOAA SWPC predicted-solar-cycle.json"})
        elif month > max(by_month, default=""):
            # One solar cycle is approximately 11 years (132 months).
            y, m = d.year, d.month - 132
            while m <= 0:
                y -= 1
                m += 12
            analogue_month = f"{y:04d}-{m:02d}"
            available = sorted(history)
            source_month = min(available, key=lambda key: abs((int(key[:4]) * 12 + int(key[5:])) -
                                                              (int(analogue_month[:4]) * 12 + int(analogue_month[5:])))) if available else None
            val = history[source_month] if source_month else (record_min + record_max) / 2
            cycle_values = list(history.values())
            out.append({"date": d.isoformat(), "solar_index": val,
                        "low": min(cycle_values) if cycle_values else val,
                        "high": max(cycle_values) if cycle_values else val,
                        "label": "cycle analogue, not a forecast", "source": "RAD-era record shifted by one ~11-year cycle"})
        else:
            raise ValueError(f"No solar forecast or RAD analogue available for {month}")
    return out


def compare_msfc(swpc_rows, ssn_path, f107_path):
    """Return mean and maximum absolute median differences for common SWPC/MSFC months."""
    def parse(path, index):
        out = {}
        with Path(path).open(encoding="ascii", errors="ignore") as f:
            for line in f:
                m = re.match(r"\s*(\d{4})\.\d+\s+([A-Z]{3})\s+([\d.]+)\s+([\d.]+)", line)
                if m:
                    month = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
                             "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}[m[2]]
                    out[f"{m[1]}-{month:02d}"] = float(m[index])
        return out
    ssn, f107 = parse(ssn_path, 4), parse(f107_path, 4)
    diffs = {"sunspot": [], "f10.7": []}
    for row in swpc_rows:
        month = row["time-tag"]
        if month in ssn:
            diffs["sunspot"].append(float(row["predicted_ssn"]) - ssn[month])
        if month in f107:
            diffs["f10.7"].append(float(row["predicted_f10.7"]) - f107[month])
    return {name: ({"n": len(v), "mean_difference": sum(v) / len(v), "mean_absolute_difference": sum(map(abs, v)) / len(v),
                    "max_absolute_difference": max(map(abs, v))} if v else {"n": 0}) for name, v in diffs.items()}
