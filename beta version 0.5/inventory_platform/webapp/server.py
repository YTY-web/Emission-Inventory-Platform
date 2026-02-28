from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import pandas as pd


# -----------------------------
# Helpers
# -----------------------------
def norm(p: str) -> str:
    return os.path.normpath(os.path.abspath(p))


def safe_str(x) -> str:
    if x is None:
        return ""
    s = str(x)
    if s.lower() in {"nan", "none"}:
        return ""
    return s.strip()


def norm_choice(x) -> str:
    """
    Normalize query values from UI.
    Treat '', None, 'None', '(none)' as empty.
    Treat 'ALL' as empty (meaning no filtering).
    """
    s = safe_str(x)
    if not s:
        return ""
    if s.lower() in {"(none)", "none"}:
        return ""
    if s.upper() == "ALL":
        return ""
    return s


def uniq_sorted(values):
    out = []
    seen = set()
    for v in values or []:
        v = safe_str(v)
        if not v:
            continue
        if v.lower() in {"(none)"}:
            continue
        if v not in seen:
            seen.add(v)
            out.append(v)
    return sorted(out)


def pick_col_case_insensitive(df: pd.DataFrame, candidates: list[str]) -> str | None:
    cols = {safe_str(c).lower(): c for c in df.columns}
    for k in candidates:
        kk = k.lower()
        if kk in cols:
            return cols[kk]
    return None


def row_has_any_data(row: pd.Series) -> bool:
    # Keep the row if ANY cell is non-empty and non-NaN
    for v in row.values.tolist():
        if v is None:
            continue
        if isinstance(v, float) and pd.isna(v):
            continue
        if safe_str(v) != "":
            return True
    return False


# -----------------------------
# Project paths
# -----------------------------
def project_paths(project_root: str):
    root = norm(project_root)
    return {
        "ROOT": root,
        "WEBAPP": norm(os.path.join(root, "inventory_platform", "webapp")),
        "STATIC": norm(os.path.join(root, "inventory_platform", "webapp", "static_min")),
        "CACHE_DIR": norm(os.path.join(root, "inventory_platform", "webapp", ".cache")),
        "EF_DIR": norm(os.path.join(root, "EF")),
        "ACTIVITY_STANDARD_MAP_PATH": norm(os.path.join(root, "sources_mapping", "EF_mapping.xlsx")),
        "YEAR_MIN": 1900,
        "YEAR_MAX": 2100,
        "YEAR_DEFAULT": 2019,
    }


# -----------------------------
# Mapping loader (drives all left UI)
# -----------------------------
class MappingIndex:
    """
    Left activity-path filters ONLY. Driven by sources_mapping/EF_mapping.xlsx.

    Final dropdowns:
      sector -> fuel -> fuel_subtypes -> data_sources -> c1 -> c2

    Notes:
      - Accepts dataset filter if the mapping has a non-empty dataset column.
      - Accepts legacy keys main_sector/subsector for compatibility.
    """

    def __init__(self, xlsx_path: str):
        self.xlsx_path = xlsx_path
        self.df = self._load()

    def _load(self) -> pd.DataFrame:
        if not os.path.exists(self.xlsx_path):
            raise FileNotFoundError(f"mapping not found: {self.xlsx_path}")

        df = pd.read_excel(self.xlsx_path, sheet_name=0, engine="openpyxl")
        if df is None or df.empty:
            raise ValueError(f"mapping is empty: {self.xlsx_path}")

        col_dataset = pick_col_case_insensitive(df, ["dataset", "db", "source_db"])

        col_sector = pick_col_case_insensitive(df, ["sector", "__sector", "main sector", "main_sector", "sector_main"])
        col_fuel = pick_col_case_insensitive(df, ["fuel", "__fuel"])
        col_fuel_sub = pick_col_case_insensitive(
            df,
            [
                "fuel-subtypes",  # IMPORTANT: allow hyphen
                "fuel subtypes",
                "fuel subtype",
                "fuel_subtypes",
                "fuel_subtype",
                "__fuel_subtypes",
                "__fuel_subtype",
            ],
        )
        col_c1 = pick_col_case_insensitive(df, ["c1", "c1_source", "c1 (source)", "c1_code", "c1_new", "c1_rya"])
        col_c2 = pick_col_case_insensitive(df, ["c2", "c2_source", "c2 (source)", "c2_code", "c2_new", "c2_rya"])
        col_ds = pick_col_case_insensitive(
            df,
            ["data sources", "data source", "data_sources", "data_source", "source", "source_name"],
        )

        def guess_contains(token: str) -> str | None:
            token = token.lower()
            for c in df.columns:
                if token in safe_str(c).lower():
                    return c
            return None

        # Safe fallbacks
        col_sector = col_sector or guess_contains("sector")
        col_fuel = col_fuel or guess_contains("fuel")
        col_fuel_sub = (
            col_fuel_sub
            or guess_contains("subtype")
            or guess_contains("sub-types")
            or guess_contains("subtypes")
        )
        col_c1 = col_c1 or guess_contains("c1")
        col_c2 = col_c2 or guess_contains("c2")
        col_ds = col_ds or guess_contains("data source") or guess_contains("source")
        col_dataset = col_dataset or guess_contains("dataset")

        out = pd.DataFrame()
        out["dataset"] = df[col_dataset] if col_dataset else ""
        out["sector"] = df[col_sector] if col_sector else ""
        out["fuel"] = df[col_fuel] if col_fuel else ""
        out["fuel_subtypes"] = df[col_fuel_sub] if col_fuel_sub else ""
        out["data_sources"] = df[col_ds] if col_ds else ""
        out["c1"] = df[col_c1] if col_c1 else ""
        out["c2"] = df[col_c2] if col_c2 else ""

        for c in out.columns:
            out[c] = out[c].map(safe_str)

        # Drop fully-empty rows
        out = out[
            (out["sector"] != "")
            | (out["fuel"] != "")
            | (out["fuel_subtypes"] != "")
            | (out["data_sources"] != "")
            | (out["c1"] != "")
            | (out["c2"] != "")
        ].reset_index(drop=True)

        if out.empty:
            raise ValueError(
                "EF_mapping index became empty after cleaning. "
                "Check that columns Sector/Fuel/Fuel-subtypes/data sources/C1/C2 contain values."
            )

        return out

    def datasets(self) -> list[str]:
        ds = uniq_sorted(self.df["dataset"].tolist())
        return ds if ds else ["IEA", "USGS", "WSA", "GFED", "OTHER"]

    def hierarchy(
        self,
        dataset: str = "",
        sector: str = "",
        fuel: str = "",
        fuel_subtypes: str = "",
        data_sources: str = "",
        c1: str = "",
        c2: str = "",
        # legacy compatibility
        main_sector: str = "",
        subsector: str = "",
        **_kwargs,
    ) -> dict:
        # Map legacy -> new
        if not sector and main_sector:
            sector = main_sector
        if not fuel and subsector:
            fuel = subsector

        dataset = norm_choice(dataset)
        sector = norm_choice(sector)
        fuel = norm_choice(fuel)
        fuel_subtypes = norm_choice(fuel_subtypes)
        data_sources = norm_choice(data_sources)
        c1 = norm_choice(c1)
        c2 = norm_choice(c2)

        base = self.df

        # dataset filter (only if dataset column actually has data)
        if dataset and (base["dataset"] != "").any():
            base = base[base["dataset"] == dataset]

        # Progressive filters in required order:
        df1 = base
        if sector:
            df1 = df1[df1["sector"] == sector]

        df2 = df1
        if fuel:
            df2 = df2[df2["fuel"] == fuel]

        df3 = df2
        if fuel_subtypes:
            df3 = df3[df3["fuel_subtypes"] == fuel_subtypes]

        df4 = df3
        if data_sources:
            df4 = df4[df4["data_sources"] == data_sources]

        df5 = df4
        if c1:
            df5 = df5[df5["c1"] == c1]

        df6 = df5
        if c2:
            df6 = df6[df6["c2"] == c2]

        # Option lists
        sectors = uniq_sorted(base["sector"].tolist())
        fuels = uniq_sorted(df1["fuel"].tolist())
        fuel_subs = uniq_sorted(df2["fuel_subtypes"].tolist())
        data_srcs = uniq_sorted(df3["data_sources"].tolist())
        c1s = uniq_sorted(df4["c1"].tolist())
        c2s = uniq_sorted(df5["c2"].tolist())

        # Return keys for new panel + legacy safety
        return {
            "sector": sectors,
            "fuel": fuels,
            "fuel_subtypes": fuel_subs,
            "data_sources": data_srcs,
            "c1": c1s,
            "c2": c2s,

            "main_sector": sectors,
            "subsector": fuels,

            # legacy placeholders
            "country": [],
            "country_id": [],
            "unit": "",
            # keep as string, but DO NOT force a default like "GFED"
            "data_source": "",
        }


# -----------------------------
# EF loader
# -----------------------------
def pick_ef_file(ef_dir: str, pollutant: str) -> str | None:
    if not os.path.isdir(ef_dir):
        return None

    pol = pollutant.strip().replace("₂", "2")
    direct = os.path.join(ef_dir, f"EF_record_{pol}_v01.xlsx")
    if os.path.exists(direct):
        return direct

    pat = re.compile(rf"^ef_record_{re.escape(pol.lower())}_v\d+\.(xlsx|xlsm|xls)$", re.IGNORECASE)

    candidates = []
    for fn in os.listdir(ef_dir):
        if pat.match(fn):
            candidates.append(os.path.join(ef_dir, fn))

    if candidates:
        candidates.sort(key=lambda p: len(os.path.basename(p)))
        return candidates[0]

    return None


def scan_pollutants_from_ef_dir(ef_dir: str) -> list[str]:
    out = []
    if not os.path.isdir(ef_dir):
        return out
    for fn in os.listdir(ef_dir):
        m = re.match(r"EF_record_(.+?)_v\d+\.xlsx$", fn, flags=re.IGNORECASE)
        if m:
            out.append(m.group(1))
    out = uniq_sorted(out)

    # Collapse PM2.5/PM10/TSP into PM (keep PM as one pollutant in UI)
    pm_tokens = {"PM2.5", "PM10", "TSP", "PM25", "PM2_5", "PM2P5"}
    has_pm = any(p.replace("₂", "2").upper() in {t.upper() for t in pm_tokens} for p in out)
    out = [p for p in out if p.replace("₂", "2").upper() not in {t.upper() for t in pm_tokens}]
    if has_pm and "PM" not in out:
        out.append("PM")
    return sorted(out)


def ef_column_generic(df: pd.DataFrame, pollutant: str) -> str | None:
    """
    For non-PAHs, non-PM:
    - prefer column exactly "EF"
    - else prefer column containing pollutant and "EF" (case-insensitive)
    - else fallback: first column containing "EF"
    """
    if "EF" in df.columns:
        return "EF"

    pol = pollutant.replace("₂", "2").strip().lower()
    ef_candidates = []
    for c in df.columns:
        cl = safe_str(c).lower()
        if "ef" in cl:
            ef_candidates.append(c)

    if not ef_candidates:
        return None

    pol_specific = [c for c in ef_candidates if pol and pol in safe_str(c).lower()]
    if pol_specific:
        pol_specific.sort(key=lambda x: len(safe_str(x)))
        return pol_specific[0]

    ef_candidates.sort(key=lambda x: len(safe_str(x)))
    return ef_candidates[0]


def _pick_meta_cols_for_ef(df: pd.DataFrame):
    col_sector = pick_col_case_insensitive(df, ["sector", "__sector"])
    col_types = pick_col_case_insensitive(df, ["types", "type"])
    col_fuel = pick_col_case_insensitive(df, ["fuel", "__fuel"])
    col_fuel_sub = pick_col_case_insensitive(
        df, ["fuel-subtypes", "fuel subtypes", "fuel subtype", "fuel_subtypes", "fuel_subtype", "__fuel_subtypes"]
    )
    col_tech = pick_col_case_insensitive(df, ["tech", "__tech", "technology", "technology split", "technology_split"])
    col_unit = pick_col_case_insensitive(df, ["unit", "ef_unit", "ef unit"])
    col_n = pick_col_case_insensitive(df, ["n", "number", "count"])
    return col_sector, col_types, col_fuel, col_fuel_sub, col_tech, col_unit, col_n


def _row_to_float(v):
    if v is None:
        return None, ""
    if isinstance(v, float) and pd.isna(v):
        return None, ""
    if isinstance(v, (int, float)):
        return float(v), ""
    s = safe_str(v)
    if not s:
        return None, ""
    try:
        return float(s), ""
    except Exception:
        return None, s


def extract_rows_generic(ef_path: str, pollutant: str) -> dict:
    """
    Return EF rows across all sheets.
    Keep a row if it has ANY data (even if EF missing).
    """
    try:
        xls = pd.ExcelFile(ef_path, engine="openpyxl")
    except Exception as e:
        return {"rows": [], "ef_file": os.path.basename(ef_path), "error": str(e)}

    rows = []
    for sh in xls.sheet_names:
        try:
            df = pd.read_excel(ef_path, sheet_name=sh, engine="openpyxl")
        except Exception:
            continue
        if df is None or df.empty:
            continue

        col_sector, col_types, col_fuel, col_fuel_sub, col_tech, col_unit, col_n = _pick_meta_cols_for_ef(df)
        col_ef = ef_column_generic(df, pollutant)

        for _, r in df.iterrows():
            if not row_has_any_data(r):
                continue

            sector = safe_str(r.get(col_sector)) if col_sector else ""
            types = safe_str(r.get(col_types)) if col_types else ""
            fuel = safe_str(r.get(col_fuel)) if col_fuel else ""
            fuel_sub = safe_str(r.get(col_fuel_sub)) if col_fuel_sub else ""

            raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
            unit = safe_str(r.get(col_unit)) if col_unit else ""
            n = r.get(col_n) if col_n else None
            if isinstance(n, float) and pd.isna(n):
                n = None

            efv = r.get(col_ef) if col_ef else None
            ef_num, ef_raw = _row_to_float(efv)

            rows.append({
                "pollutant": pollutant,
                "sheet": safe_str(sh),

                "sector": sector,
                "types": types,
                "fuel": fuel,
                "fuel_subtypes": fuel_sub,

                "tech": raw_tech,
                "ef": ef_num,
                "ef_raw": (ef_raw if ef_num is None else None),
                "unit": unit,
                "n": n,
            })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


# -----------------------------
# PM (KEEP OLD BEHAVIOR)
# -----------------------------
def extract_pm_subpollutants(ef_path: str) -> dict:
    items = [
        {"code": "PM2.5", "name": "PM2.5"},
        {"code": "PM10", "name": "PM10"},
        {"code": "TSP", "name": "TSP"},
        {"code": "Mix", "name": "Mix"},
    ]
    return {"items": items, "ef_file": os.path.basename(ef_path)}


def extract_pm_rows_for_sub(ef_path: str, sub_code: str) -> dict:
    sub_to_col = {
        "PM2.5": "EF_PM2.5",
        "PM10": "EF_PM10",
        "TSP": "EF_TSP",
        "Mix": "EF_Mix",
    }
    col_target = sub_to_col.get(sub_code)
    if not col_target:
        return {"rows": [], "ef_file": os.path.basename(ef_path), "warning": f"Unknown PM sub: {sub_code}"}

    try:
        xls = pd.ExcelFile(ef_path, engine="openpyxl")
    except Exception as e:
        return {"rows": [], "ef_file": os.path.basename(ef_path), "error": str(e)}

    rows = []
    for sh in xls.sheet_names:
        try:
            df = pd.read_excel(ef_path, sheet_name=sh, engine="openpyxl")
        except Exception:
            continue
        if df is None or df.empty:
            continue
        if col_target not in df.columns:
            continue

        col_sector, col_types, col_fuel, col_fuel_sub, col_tech, col_unit, col_n = _pick_meta_cols_for_ef(df)

        for _, r in df.iterrows():
            if not row_has_any_data(r):
                continue

            sector = safe_str(r.get(col_sector)) if col_sector else ""
            types = safe_str(r.get(col_types)) if col_types else ""
            fuel = safe_str(r.get(col_fuel)) if col_fuel else ""
            fuel_sub = safe_str(r.get(col_fuel_sub)) if col_fuel_sub else ""

            raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
            unit = safe_str(r.get(col_unit)) if col_unit else ""
            n = r.get(col_n) if col_n else None
            if isinstance(n, float) and pd.isna(n):
                n = None

            efv = r.get(col_target)
            ef_num, ef_raw = _row_to_float(efv)

            rows.append({
                "pollutant": "PM",
                "sub": sub_code,
                "sheet": safe_str(sh),

                "sector": sector,
                "types": types,
                "fuel": fuel,
                "fuel_subtypes": fuel_sub,

                "tech": raw_tech,
                "ef": ef_num,
                "ef_raw": (ef_raw if ef_num is None else None),
                "unit": unit,
                "n": n,
            })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


# -----------------------------
# PAHs (KEEP OLD BEHAVIOR)
# -----------------------------
def _detect_pahs_subpollutant_columns(df: pd.DataFrame) -> list[str]:
    meta_exact = {
        "first author",
        "year of publishment",
        "year of publication",
        "publication year",
        "authors",
        "author",
        "country",
        "country id",
        "region",
        "reference",
        "ref",
        "ref_code",
        "ref code",
        "doi",
        "title",
        "journal",
        "note",
        "notes",
        "comment",
        "comments",
        "unit",
        "n",
        "number",
        "count",
        "mce",
        "sector",
        "types",
        "subsector",
        "fuel",
        "fuel subtype",
        "fuel-subtypes",
        "fuel subtypes",
        "activity",
        "technology",
        "technology split",
        "tech",
        "__tech",
        "control measure",
        "control",
        "ef",
        "ef unit",
        "ef_unit",
    }

    meta_pat = re.compile(
        r"(author|publish|publication|year|country|region|ref|reference|doi|journal|title|note|comment|unit|sector|types|subsector|fuel|activity|technology|control|mce)\b",
        flags=re.IGNORECASE,
    )

    out: list[str] = []
    for c in df.columns:
        name = safe_str(c)
        if not name:
            continue
        low = name.lower()

        if low in meta_exact:
            continue
        if meta_pat.search(low):
            continue

        s = pd.to_numeric(df[c], errors="coerce")
        if int(s.notna().sum()) == 0:
            continue

        out.append(name)

    return out


def extract_pahs_subpollutants(ef_path: str) -> dict:
    try:
        df = pd.read_excel(ef_path, sheet_name="PAHs", engine="openpyxl")
        sheet_used = "PAHs"
    except Exception:
        xls = pd.ExcelFile(ef_path, engine="openpyxl")
        sheet_used = None
        for sh in xls.sheet_names:
            if "pahs" in safe_str(sh).lower():
                sheet_used = sh
                break
        if not sheet_used:
            return {"items": [], "ef_file": os.path.basename(ef_path), "warning": "No PAHs sheet found."}
        df = pd.read_excel(ef_path, sheet_name=sheet_used, engine="openpyxl")

    if df is None or df.empty:
        return {"items": [], "ef_file": os.path.basename(ef_path)}

    cols = _detect_pahs_subpollutant_columns(df)
    items = [{"code": c, "name": c} for c in cols]
    return {"items": items, "ef_file": os.path.basename(ef_path), "sheet": sheet_used}


def extract_pahs_rows_for_sub(ef_path: str, sub_name: str) -> dict:
    try:
        df = pd.read_excel(ef_path, sheet_name="PAHs", engine="openpyxl")
        sheet_used = "PAHs"
    except Exception:
        xls = pd.ExcelFile(ef_path, engine="openpyxl")
        sheet_used = None
        for sh in xls.sheet_names:
            if "pahs" in safe_str(sh).lower():
                sheet_used = sh
                break
        if not sheet_used:
            return {"rows": [], "ef_file": os.path.basename(ef_path), "warning": "No PAHs sheet found."}
        df = pd.read_excel(ef_path, sheet_name=sheet_used, engine="openpyxl")

    if df is None or df.empty:
        return {"rows": [], "ef_file": os.path.basename(ef_path)}

    if sub_name not in df.columns:
        return {"rows": [], "ef_file": os.path.basename(ef_path), "warning": f"PAHs column not found: {sub_name}"}

    col_sector, col_types, col_fuel, col_fuel_sub, col_tech, col_unit, col_n = _pick_meta_cols_for_ef(df)

    rows = []
    for _, r in df.iterrows():
        if not row_has_any_data(r):
            continue

        sector = safe_str(r.get(col_sector)) if col_sector else ""
        types = safe_str(r.get(col_types)) if col_types else ""
        fuel = safe_str(r.get(col_fuel)) if col_fuel else ""
        fuel_sub = safe_str(r.get(col_fuel_sub)) if col_fuel_sub else ""

        raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
        unit = safe_str(r.get(col_unit)) if col_unit else ""
        n = r.get(col_n) if col_n else None
        if isinstance(n, float) and pd.isna(n):
            n = None

        efv = r.get(sub_name)
        ef_num, ef_raw = _row_to_float(efv)

        rows.append({
            "pollutant": "PAHs",
            "sub": sub_name,
            "sheet": sheet_used,

            "sector": sector,
            "types": types,
            "fuel": fuel,
            "fuel_subtypes": fuel_sub,

            "tech": raw_tech,
            "ef": ef_num,
            "ef_raw": (ef_raw if ef_num is None else None),
            "unit": unit,
            "n": n,
        })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


# -----------------------------
# Scenario filtering (server-side EF linkage)
# -----------------------------
def _apply_ef_filters(rows: list[dict], qs: dict) -> list[dict]:
    """
    Filter EF rows by left-panel selections (if provided).
    Uses exact match on normalized strings.
    """
    sector = norm_choice(qs.get("sector") or qs.get("main_sector"))
    fuel = norm_choice(qs.get("fuel") or qs.get("subsector"))
    fuel_subtypes = norm_choice(qs.get("fuel_subtypes") or qs.get("fuel_subtype"))
    types = norm_choice(qs.get("types"))
    tech = norm_choice(qs.get("tech"))

    def ok(r: dict) -> bool:
        if sector and safe_str(r.get("sector")) != sector:
            return False
        if fuel and safe_str(r.get("fuel")) != fuel:
            return False
        if fuel_subtypes and safe_str(r.get("fuel_subtypes")) != fuel_subtypes:
            return False
        if types and safe_str(r.get("types")) != types:
            return False
        if tech and safe_str(r.get("tech")) != tech:
            return False
        return True

    return [r for r in rows if ok(r)]


# -----------------------------
# HTTP Handler
# -----------------------------
class Handler(SimpleHTTPRequestHandler):
    server_version = "EmissionHorizon/1.0"

    @property
    def cfg(self):
        return self.server.cfg

    @property
    def cache(self):
        return self.server.cache

    def _send_json(self, obj, status=200):
        b = json.dumps(obj, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: (v[0] if isinstance(v, list) else v) for k, v in parse_qs(parsed.query).items()}

        if path == "/" or path == "/index.html":
            self.send_response(302)
            self.send_header("Location", "/static/index.html")
            self.end_headers()
            return

        if path == "/api/meta":
            return self.handle_meta()
        if path == "/api/hierarchy":
            return self.handle_hierarchy(qs)
        if path == "/api/sub_pollutants":
            return self.handle_sub_pollutants(qs)
        if path == "/api/scenario":
            return self.handle_scenario(qs)

        return super().do_GET()

    # ---------- APIs ----------
    def _get_mapping(self) -> MappingIndex:
        k = "mapping::index"
        mi = self.cache.get(k)
        if mi is None:
            mi = MappingIndex(self.cfg["ACTIVITY_STANDARD_MAP_PATH"])
            self.cache[k] = mi
        return mi

    def handle_meta(self):
        mapping_error = ""
        try:
            mi = self._get_mapping()
            datasets = ["ALL"] + mi.datasets()
        except Exception as e:
            mi = None
            datasets = ["ALL", "IEA", "USGS", "WSA", "GFED", "OTHER"]
            mapping_error = f"{type(e).__name__}: {e}"

        pollutants = scan_pollutants_from_ef_dir(self.cfg["EF_DIR"])

        ef_files = 0
        if os.path.isdir(self.cfg["EF_DIR"]):
            for fn in os.listdir(self.cfg["EF_DIR"]):
                if fn.lower().startswith("ef_record_") and fn.lower().endswith((".xlsx", ".xlsm", ".xls")):
                    ef_files += 1

        obj = {
            "datasets": datasets,
            "year_min": self.cfg.get("YEAR_MIN", 1900),
            "year_max": self.cfg.get("YEAR_MAX", 2100),
            "year_default": self.cfg.get("YEAR_DEFAULT", 2019),
            "pollutants": pollutants,
            "ef_files": ef_files,
        }
        if mapping_error:
            obj["mapping_error"] = mapping_error

        return self._send_json(obj, 200)

    def handle_hierarchy(self, qs):
        try:
            mi = self._get_mapping()

            dataset = safe_str(qs.get("dataset"))
            sector = safe_str(qs.get("sector")) or safe_str(qs.get("main_sector"))
            fuel = safe_str(qs.get("fuel")) or safe_str(qs.get("subsector"))
            fuel_subtypes = safe_str(qs.get("fuel_subtypes") or qs.get("fuel_subtype"))
            data_sources = safe_str(qs.get("data_sources") or qs.get("data_source"))
            c1 = safe_str(qs.get("c1"))
            c2 = safe_str(qs.get("c2"))

            out = mi.hierarchy(
                dataset=dataset,
                sector=sector,
                fuel=fuel,
                fuel_subtypes=fuel_subtypes,
                data_sources=data_sources,
                c1=c1,
                c2=c2,
                main_sector=safe_str(qs.get("main_sector")),
                subsector=safe_str(qs.get("subsector")),
            )

            out["dataset"] = ["ALL"] + mi.datasets()
            out["selected_dataset"] = (dataset if dataset else "ALL")
            return self._send_json(out, 200)

        except Exception as e:
            return self._send_json(
                {
                    "sector": [],
                    "fuel": [],
                    "fuel_subtypes": [],
                    "data_sources": [],
                    "c1": [],
                    "c2": [],
                    "dataset": ["ALL", "IEA", "USGS", "WSA", "GFED", "OTHER"],
                    "selected_dataset": safe_str(qs.get("dataset")) or "ALL",
                    "error": f"{type(e).__name__}: {e}",
                    "main_sector": [],
                    "subsector": [],
                    "country": [],
                    "country_id": [],
                    "unit": "",
                    "data_source": "",
                },
                200,
            )

    def handle_sub_pollutants(self, qs):
        pollutant = safe_str(qs.get("pollutant")).replace("₂", "2")
        if pollutant not in {"PAHs", "PM"}:
            return self._send_json({"items": []}, 200)

        ef_path = pick_ef_file(self.cfg["EF_DIR"], pollutant)
        if ef_path is None:
            return self._send_json({"items": [], "warning": f"No EF workbook matched pollutant={pollutant}."}, 200)

        st = os.stat(ef_path)
        key = f"subs::{pollutant}::{os.path.basename(ef_path)}::{int(st.st_mtime)}::{int(st.st_size)}"
        cached = self.cache.get(key)
        if cached is None:
            if pollutant == "PAHs":
                cached = extract_pahs_subpollutants(ef_path)
            else:
                cached = extract_pm_subpollutants(ef_path)
            self.cache[key] = cached
        return self._send_json(cached, 200)

    def handle_scenario(self, qs):
        pollutant = safe_str(qs.get("pollutant")).replace("₂", "2")
        sub = safe_str(qs.get("sub"))

        if not pollutant:
            return self._send_json({"rows": [], "ef_file": ""}, 200)

        ef_path = pick_ef_file(self.cfg["EF_DIR"], pollutant)
        if ef_path is None:
            return self._send_json({"rows": [], "ef_file": "", "warning": f"No EF workbook matched pollutant={pollutant}."}, 200)

        st = os.stat(ef_path)
        base_key = f"ef::{pollutant}::{os.path.basename(ef_path)}::{int(st.st_mtime)}::{int(st.st_size)}"

        # PM/PAHs use sub-selection mode (KEEP OLD BEHAVIOR)
        if pollutant == "PM":
            if not sub:
                return self._send_json({"rows": [], "ef_file": os.path.basename(ef_path)}, 200)
            key = base_key + f"::sub::{sub}"
            cached = self.cache.get(key)
            if cached is None:
                cached = extract_pm_rows_for_sub(ef_path, sub)
                self.cache[key] = cached
            # EF linkage by left selections
            cached = dict(cached)
            cached["rows"] = _apply_ef_filters(cached.get("rows", []), qs)
            return self._send_json(cached, 200)

        if pollutant == "PAHs":
            if not sub:
                return self._send_json({"rows": [], "ef_file": os.path.basename(ef_path)}, 200)
            key = base_key + f"::sub::{sub}"
            cached = self.cache.get(key)
            if cached is None:
                cached = extract_pahs_rows_for_sub(ef_path, sub)
                self.cache[key] = cached
            cached = dict(cached)
            cached["rows"] = _apply_ef_filters(cached.get("rows", []), qs)
            return self._send_json(cached, 200)

        # Generic pollutants (CO2/CO/NOx/SO2/BC/OC/BrC/etc)
        cached = self.cache.get(base_key)
        if cached is None:
            cached = extract_rows_generic(ef_path, pollutant)
            self.cache[base_key] = cached

        cached = dict(cached)
        cached["rows"] = _apply_ef_filters(cached.get("rows", []), qs)
        return self._send_json(cached, 200)


def run():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", required=True, help="Path to demo_platform root")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()

    cfg = project_paths(args.project_root)

    os.makedirs(cfg["CACHE_DIR"], exist_ok=True)
    os.makedirs(cfg["STATIC"], exist_ok=True)

    # Serve static_min from STATIC directory
    os.chdir(cfg["STATIC"])

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.cfg = cfg
    httpd.cache = {}

    print(f"[OK] Serving static_min from: {cfg['STATIC']}")
    print(f"[OK] Activity mapping: {cfg['ACTIVITY_STANDARD_MAP_PATH']}")
    print(f"[OK] EF dir: {cfg['EF_DIR']}")
    print(f"[OK] URL: http://{args.host}:{args.port}/index.html")
    print("[OK] APIs: /api/meta  /api/hierarchy  /api/sub_pollutants  /api/scenario")
    httpd.serve_forever()


if __name__ == "__main__":
    run()