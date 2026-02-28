from __future__ import annotations

import argparse
import json
import os
import re
import threading
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import pandas as pd


# -----------------------------
# Helpers
# -----------------------------
def safe_str(x) -> str:
    if x is None:
        return ""
    s = str(x).strip()
    if s.lower() in {"nan", "none", "(none)"}:
        return ""
    return s


def norm_choice(x: str) -> str:
    """
    Normalize UI choice strings:
    - "ALL" / "(ALL)" => ""
    - "none" / "(none)" => ""
    - keep others as-is
    """
    s = safe_str(x)
    if not s:
        return ""
    up = s.strip().upper()
    if up in {"ALL", "(ALL)", "NONE", "(NONE)"}:
        return ""
    return s


def norm_path(p: str) -> str:
    return os.path.normpath(os.path.abspath(p))


def uniq_sorted(values):
    out = []
    seen = set()
    for v in values or []:
        v = safe_str(v)
        if not v:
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
    for v in row.values.tolist():
        if v is None:
            continue
        if isinstance(v, float) and pd.isna(v):
            continue
        if safe_str(v) != "":
            return True
    return False


def canon_pollutant(tok: str) -> str:
    """
    Canonical pollutant label for UI.
    """
    t = safe_str(tok).replace("₂", "2")
    u = t.upper()

    mapping = {
        "CO2": "CO2",
        "CO": "CO",
        "SO2": "SO2",
        "NOX": "NOx",
        "NOX_": "NOx",
        "NOX-": "NOx",
        "BC": "BC",
        "OC": "OC",
        "BRC": "BrC",
        "BRC ": "BrC",
        "PAHS": "PAHs",
        "PM": "PM",
    }

    if u in mapping:
        return mapping[u]

    # Keep original casing for unknown pollutants
    return t


# -----------------------------
# Project paths
# -----------------------------
def project_paths(project_root: str):
    root = norm_path(project_root)
    return {
        "ROOT": root,
        "WEBAPP": norm_path(os.path.join(root, "inventory_platform", "webapp")),
        "STATIC": norm_path(os.path.join(root, "inventory_platform", "webapp", "static")),
        "CACHE_DIR": norm_path(os.path.join(root, "inventory_platform", "webapp", ".cache")),
        "EF_DIR": norm_path(os.path.join(root, "EF")),
        "ACTIVITY_STANDARD_MAP_PATH": norm_path(os.path.join(root, "sources_mapping", "EF_mapping.xlsx")),
        "YEAR_MIN": 1900,
        "YEAR_MAX": 2100,
        "YEAR_DEFAULT": 2019,
    }


# -----------------------------
# Mapping loader (drives cascading UI)
# -----------------------------
class MappingIndex:
    """
    Cascading filters are driven by sources_mapping/EF_mapping.xlsx.

    Required fields (best-effort column detection):
      dataset (a.k.a. "data sources") -> sector -> fuel -> fuel_subtypes -> c1 -> c2

    Also extracts tech code matrix (columns starting with "Tech").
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

        col_sector = pick_col_case_insensitive(df, ["sector", "__sector", "main sector", "main_sector"])
        col_fuel = pick_col_case_insensitive(df, ["fuel", "__fuel", "type", "types"])
        col_fuel_sub = pick_col_case_insensitive(
            df,
            [
                "fuel-subtypes",
                "fuel subtypes",
                "fuel subtype",
                "fuel_subtypes",
                "fuel_subtype",
                "__fuel_subtypes",
                "__fuel_subtype",
            ],
        )
        col_c1 = pick_col_case_insensitive(df, ["c1", "c1_source", "c1 (source)", "c1_code"])
        col_c2 = pick_col_case_insensitive(df, ["c2", "c2_source", "c2 (source)", "c2_code"])

        # "dataset" might not exist; in your table it's "data sources"
        col_dataset = pick_col_case_insensitive(df, ["dataset", "db", "source_db"])
        col_data_sources = pick_col_case_insensitive(df, ["data sources", "data source", "data_sources", "data_source", "source"])

        if col_dataset is None:
            col_dataset = col_data_sources  # fallback to "data sources"

        def guess_contains(token: str) -> str | None:
            t = token.lower()
            for c in df.columns:
                if t in safe_str(c).lower():
                    return c
            return None

        col_sector = col_sector or guess_contains("sector")
        col_fuel = col_fuel or guess_contains("fuel")
        col_fuel_sub = col_fuel_sub or guess_contains("subtype") or guess_contains("sub-types") or guess_contains("subtypes")
        col_c1 = col_c1 or guess_contains("c1")
        col_c2 = col_c2 or guess_contains("c2")
        col_dataset = col_dataset or guess_contains("data sources") or guess_contains("dataset")

        tech_cols = []
        for c in df.columns:
            name = safe_str(c)
            if not name:
                continue
            if name.lower().startswith("tech"):
                tech_cols.append(c)

        out = pd.DataFrame()
        out["dataset"] = df[col_dataset] if col_dataset else ""
        out["sector"] = df[col_sector] if col_sector else ""
        out["fuel"] = df[col_fuel] if col_fuel else ""
        out["fuel_subtypes"] = df[col_fuel_sub] if col_fuel_sub else ""
        out["c1"] = df[col_c1] if col_c1 else ""
        out["c2"] = df[col_c2] if col_c2 else ""

        # Flatten tech matrix into a single pipe-separated field
        tech_tokens = []
        if tech_cols:
            for _, r in df.iterrows():
                toks = []
                for tc in tech_cols:
                    v = safe_str(r.get(tc))
                    if v:
                        toks.append(v)
                tech_tokens.append("|".join(toks))
        else:
            tech_tokens = [""] * len(df)

        out["tech_tokens"] = tech_tokens

        for c in out.columns:
            out[c] = out[c].map(safe_str)

        out = out[
            (out["dataset"] != "")
            | (out["sector"] != "")
            | (out["fuel"] != "")
            | (out["fuel_subtypes"] != "")
            | (out["c1"] != "")
            | (out["c2"] != "")
        ].reset_index(drop=True)

        if out.empty:
            raise ValueError(
                "EF_mapping index became empty after cleaning. "
                "Check that Sector/Fuel/Fuel-subtypes/C1/C2/data sources contain values."
            )

        return out

    def datasets(self) -> list[str]:
        ds = uniq_sorted(self.df["dataset"].tolist())
        return ds if ds else ["IEA", "USGS", "WSA", "GFED", "OTHER"]

    def _apply_filters(self, dataset: str, sector: str, fuel: str, fuel_subtypes: str, c1: str, c2: str) -> pd.DataFrame:
        dataset = norm_choice(dataset)
        sector = norm_choice(sector)
        fuel = norm_choice(fuel)
        fuel_subtypes = norm_choice(fuel_subtypes)
        c1 = norm_choice(c1)
        c2 = norm_choice(c2)

        base = self.df
        if dataset:
            base = base[base["dataset"] == dataset]
        if sector:
            base = base[base["sector"] == sector]
        if fuel:
            base = base[base["fuel"] == fuel]
        if fuel_subtypes:
            base = base[base["fuel_subtypes"] == fuel_subtypes]
        if c1:
            base = base[base["c1"] == c1]
        if c2:
            base = base[base["c2"] == c2]
        return base

    def tech_codes(self, dataset: str = "", sector: str = "", fuel: str = "", fuel_subtypes: str = "", c1: str = "", c2: str = "") -> list[str]:
        df = self._apply_filters(dataset, sector, fuel, fuel_subtypes, c1, c2)
        toks = []
        for s in df["tech_tokens"].tolist():
            for t in safe_str(s).split("|"):
                tt = safe_str(t)
                if tt:
                    toks.append(tt)
        return uniq_sorted(toks)

    def hierarchy(self, dataset: str = "", sector: str = "", fuel: str = "", fuel_subtypes: str = "", c1: str = "", c2: str = "") -> dict:
        dataset = norm_choice(dataset)
        sector = norm_choice(sector)
        fuel = norm_choice(fuel)
        fuel_subtypes = norm_choice(fuel_subtypes)
        c1 = norm_choice(c1)
        c2 = norm_choice(c2)

        base = self.df
        if dataset:
            base = base[base["dataset"] == dataset]

        df1 = base if not sector else base[base["sector"] == sector]
        df2 = df1 if not fuel else df1[df1["fuel"] == fuel]
        df3 = df2 if not fuel_subtypes else df2[df2["fuel_subtypes"] == fuel_subtypes]
        df4 = df3 if not c1 else df3[df3["c1"] == c1]
        df5 = df4 if not c2 else df4[df4["c2"] == c2]

        return {
            "dataset": self.datasets(),
            "sector": uniq_sorted(base["sector"].tolist()),
            "fuel": uniq_sorted(df1["fuel"].tolist()),
            "fuel_subtypes": uniq_sorted(df2["fuel_subtypes"].tolist()),
            "c1": uniq_sorted(df3["c1"].tolist()),
            "c2": uniq_sorted(df4["c2"].tolist()),
            "tech_codes": self.tech_codes(dataset, sector, fuel, fuel_subtypes, c1, c2),
        }


# -----------------------------
# EF loader
# -----------------------------
def pick_ef_file(ef_dir: str, pollutant: str) -> str | None:
    if not os.path.isdir(ef_dir):
        return None

    pol = canon_pollutant(pollutant).replace("₂", "2")
    try_names = [pol]

    # file might be NOX while UI is NOx
    if pol == "NOx":
        try_names.extend(["NOX", "Nox"])

    # direct v01 first
    for name in try_names:
        direct = os.path.join(ef_dir, f"EF_record_{name}_v01.xlsx")
        if os.path.exists(direct):
            return direct

    # token match EF_record_{POL}_vNN.(xlsx/xlsm/xls)
    for name in try_names:
        pat = re.compile(rf"^ef_record_{re.escape(name.lower())}_v\d+\.(xlsx|xlsm|xls)$", re.IGNORECASE)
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
        m = re.match(r"EF_record_(.+?)_v\d+\.(xlsx|xlsm|xls)$", fn, flags=re.IGNORECASE)
        if m:
            out.append(canon_pollutant(m.group(1)))

    out = uniq_sorted(out)

    # Collapse PM variants into PM
    pm_tokens = {"PM2.5", "PM10", "TSP", "PM25", "PM2_5", "PM2P5"}
    has_pm = any(p.replace("₂", "2").upper() in {t.upper() for t in pm_tokens} for p in out)
    out = [p for p in out if p.replace("₂", "2").upper() not in {t.upper() for t in pm_tokens}]
    if has_pm and "PM" not in out:
        out.append("PM")

    # Ensure NOx is present if any NOX existed
    if "NOX" in [p.upper() for p in out] and "NOx" not in out:
        out.append("NOx")

    return sorted(uniq_sorted(out))


def ef_column_generic(df: pd.DataFrame, pollutant: str) -> str | None:
    if "EF" in df.columns:
        return "EF"

    pol = canon_pollutant(pollutant).replace("₂", "2").strip().lower()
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


def extract_rows_generic(ef_path: str, pollutant: str) -> dict:
    """
    Return EF rows across all sheets.
    Keeps a row if it has ANY data (user requirement).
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

        col_sector = pick_col_case_insensitive(df, ["sector", "__sector"])
        col_types = pick_col_case_insensitive(df, ["types", "type", "__types", "__type"])
        col_fuel = pick_col_case_insensitive(df, ["fuel", "__fuel"])
        col_fuel_sub = pick_col_case_insensitive(
            df,
            ["fuel-subtypes", "fuel subtypes", "fuel subtype", "fuel_subtypes", "fuel_subtype", "__fuel_subtypes", "__fuel_subtype"],
        )

        col_tech = pick_col_case_insensitive(df, ["technology split", "technology", "tech", "__tech"])
        col_unit = pick_col_case_insensitive(df, ["unit", "ef_unit", "ef unit"])
        col_n = pick_col_case_insensitive(df, ["n", "number", "count"])
        col_ef = ef_column_generic(df, pollutant)

        for _, r in df.iterrows():
            if not row_has_any_data(r):
                continue

            raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
            unit = safe_str(r.get(col_unit)) if col_unit else ""
            n = r.get(col_n) if col_n else None
            if isinstance(n, float) and pd.isna(n):
                n = None

            efv = r.get(col_ef) if col_ef else None
            ef_raw = safe_str(efv)
            ef_num = None
            if efv is None or (isinstance(efv, float) and pd.isna(efv)) or ef_raw == "":
                ef_num = None
            elif isinstance(efv, (int, float)):
                ef_num = float(efv)
            else:
                try:
                    ef_num = float(str(efv).strip())
                except Exception:
                    ef_num = None

            sector = safe_str(r.get(col_sector)) if col_sector else ""
            types = safe_str(r.get(col_types)) if col_types else ""
            fuel = safe_str(r.get(col_fuel)) if col_fuel else ""
            fuel_subtypes = safe_str(r.get(col_fuel_sub)) if col_fuel_sub else ""

            rows.append({
                "pollutant": canon_pollutant(pollutant),
                "sheet": safe_str(sh),
                "sector": sector,
                "types": types,
                "fuel": fuel,
                "fuel_subtypes": fuel_subtypes,
                "tech": raw_tech,
                "ef": ef_num,
                "ef_raw": (ef_raw if ef_num is None else None),
                "unit": unit,
                "n": n,
            })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


def extract_pm_subpollutants(_ef_path: str) -> dict:
    items = [
        {"code": "PM2.5", "name": "PM2.5"},
        {"code": "PM10", "name": "PM10"},
        {"code": "TSP", "name": "TSP"},
        {"code": "Mix", "name": "Mix"},
    ]
    return {"items": items}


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

        col_tech = pick_col_case_insensitive(df, ["technology split", "technology", "tech", "__tech"])
        col_unit = pick_col_case_insensitive(df, ["unit", "ef_unit", "ef unit"])
        col_n = pick_col_case_insensitive(df, ["n", "number", "count"])

        for _, r in df.iterrows():
            if not row_has_any_data(r):
                continue

            raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
            unit = safe_str(r.get(col_unit)) if col_unit else ""
            n = r.get(col_n) if col_n else None
            if isinstance(n, float) and pd.isna(n):
                n = None

            efv = r.get(col_target)
            ef_raw = safe_str(efv)
            ef_num = None
            if efv is None or (isinstance(efv, float) and pd.isna(efv)) or ef_raw == "":
                ef_num = None
            elif isinstance(efv, (int, float)):
                ef_num = float(efv)
            else:
                try:
                    ef_num = float(str(efv).strip())
                except Exception:
                    ef_num = None

            rows.append({
                "pollutant": "PM",
                "sub": sub_code,
                "sheet": safe_str(sh),
                "tech": raw_tech,
                "ef": ef_num,
                "ef_raw": (ef_raw if ef_num is None else None),
                "unit": unit,
                "n": n,
            })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


def _detect_pahs_subpollutant_columns(df: pd.DataFrame) -> list[str]:
    meta_exact = {
        "first author", "year of publishment", "year of publication", "publication year",
        "authors", "author", "country", "country id", "region", "reference", "ref", "ref_code",
        "ref code", "doi", "title", "journal", "note", "notes", "comment", "comments",
        "unit", "n", "number", "count", "mce", "sector", "subsector", "fuel", "fuel subtype",
        "activity", "technology", "technology split", "tech", "__tech", "control measure", "control",
        "ef", "ef unit", "ef_unit",
    }

    meta_pat = re.compile(
        r"(author|publish|publication|year|country|region|ref|reference|doi|journal|title|note|comment|unit|sector|subsector|fuel|activity|technology|control|mce)\b",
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

    col_tech = pick_col_case_insensitive(df, ["technology split", "technology", "tech", "__tech"])
    col_unit = pick_col_case_insensitive(df, ["unit", "ef_unit", "ef unit"])
    col_n = pick_col_case_insensitive(df, ["n", "number", "count"])

    rows = []
    for _, r in df.iterrows():
        if not row_has_any_data(r):
            continue

        raw_tech = safe_str(r.get(col_tech)) if col_tech else ""
        unit = safe_str(r.get(col_unit)) if col_unit else ""
        n = r.get(col_n) if col_n else None
        if isinstance(n, float) and pd.isna(n):
            n = None

        efv = r.get(sub_name)
        ef_raw = safe_str(efv)
        ef_num = None
        if efv is None or (isinstance(efv, float) and pd.isna(efv)) or ef_raw == "":
            ef_num = None
        elif isinstance(efv, (int, float)):
            ef_num = float(efv)
        else:
            try:
                ef_num = float(str(efv).strip())
            except Exception:
                ef_num = None

        rows.append({
            "pollutant": "PAHs",
            "sub": sub_name,
            "sheet": sheet_used,
            "tech": raw_tech,
            "ef": ef_num,
            "ef_raw": (ef_raw if ef_num is None else None),
            "unit": unit,
            "n": n,
        })

    return {"rows": rows, "ef_file": os.path.basename(ef_path)}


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

    @property
    def lock(self):
        return self.server.lock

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

        try:
            if path == "/api/meta":
                return self.handle_meta()
            if path == "/api/hierarchy":
                return self.handle_hierarchy(qs)
            if path == "/api/sub_pollutants":
                return self.handle_sub_pollutants(qs)
            if path == "/api/scenario":
                return self.handle_scenario(qs)
        except Exception as e:
            return self._send_json({"error": f"{type(e).__name__}: {e}"}, 200)

        return super().do_GET()

    # ---------- mapping ----------
    def _get_mapping(self) -> MappingIndex:
        k = "mapping::index"
        with self.lock:
            mi = self.cache.get(k)
            if mi is None:
                mi = MappingIndex(self.cfg["ACTIVITY_STANDARD_MAP_PATH"])
                self.cache[k] = mi
            return mi

    def handle_meta(self):
        mapping_error = ""
        try:
            mi = self._get_mapping()
            datasets = mi.datasets()
        except Exception as e:
            datasets = ["IEA", "USGS", "WSA", "GFED", "OTHER"]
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
            sector = safe_str(qs.get("sector"))
            fuel = safe_str(qs.get("fuel"))
            fuel_subtypes = safe_str(qs.get("fuel_subtypes") or qs.get("fuel_subtype") or qs.get("fuel-subtypes"))
            c1 = safe_str(qs.get("c1"))
            c2 = safe_str(qs.get("c2"))

            out = mi.hierarchy(
                dataset=dataset,
                sector=sector,
                fuel=fuel,
                fuel_subtypes=fuel_subtypes,
                c1=c1,
                c2=c2,
            )
            out["selected_dataset"] = dataset
            return self._send_json(out, 200)

        except Exception as e:
            return self._send_json(
                {
                    "dataset": ["IEA", "USGS", "WSA", "GFED", "OTHER"],
                    "sector": [],
                    "fuel": [],
                    "fuel_subtypes": [],
                    "c1": [],
                    "c2": [],
                    "tech_codes": [],
                    "selected_dataset": safe_str(qs.get("dataset")),
                    "error": f"{type(e).__name__}: {e}",
                },
                200,
            )

    # ---------- sub pollutants ----------
    def handle_sub_pollutants(self, qs):
        pollutant = canon_pollutant(safe_str(qs.get("pollutant")))

        if pollutant not in {"PAHs", "PM"}:
            return self._send_json({"items": []}, 200)

        ef_path = pick_ef_file(self.cfg["EF_DIR"], pollutant)
        if ef_path is None:
            return self._send_json({"items": [], "warning": f"No EF workbook matched pollutant={pollutant}."}, 200)

        st = os.stat(ef_path)
        key = f"subs::{pollutant}::{os.path.basename(ef_path)}::{int(st.st_mtime)}::{int(st.st_size)}"

        with self.lock:
            cached = self.cache.get(key)
            if cached is None:
                if pollutant == "PAHs":
                    cached = extract_pahs_subpollutants(ef_path)
                else:
                    cached = extract_pm_subpollutants(ef_path)
                self.cache[key] = cached

        cached["ef_file"] = os.path.basename(ef_path)
        return self._send_json(cached, 200)

    # ---------- scenario ----------
    def handle_scenario(self, qs):
        pollutant = canon_pollutant(safe_str(qs.get("pollutant")))
        sub = safe_str(qs.get("sub"))

        # filter keys (these are optional; EF sheets might not have them)
        sector = safe_str(qs.get("sector"))
        types = safe_str(qs.get("types") or qs.get("type"))
        fuel = safe_str(qs.get("fuel"))
        fuel_subtypes = safe_str(qs.get("fuel_subtypes") or qs.get("fuel_subtype") or qs.get("fuel-subtypes"))
        tech = safe_str(qs.get("tech") or qs.get("__tech"))
        unit = safe_str(qs.get("unit") or qs.get("ef_unit"))

        if not pollutant:
            return self._send_json({"rows": [], "ef_file": ""}, 200)

        ef_path = pick_ef_file(self.cfg["EF_DIR"], pollutant)
        if ef_path is None:
            return self._send_json({"rows": [], "ef_file": "", "warning": f"No EF workbook matched pollutant={pollutant}."}, 200)

        st = os.stat(ef_path)
        base_key = f"ef::{pollutant}::{os.path.basename(ef_path)}::{int(st.st_mtime)}::{int(st.st_size)}"

        # Serialize excel reading (prevents random crashes)
        with self.lock:
            if pollutant == "PM":
                if not sub:
                    return self._send_json({"rows": [], "ef_file": os.path.basename(ef_path)}, 200)
                key = base_key + f"::sub::{sub}"
                cached = self.cache.get(key)
                if cached is None:
                    cached = extract_pm_rows_for_sub(ef_path, sub)
                    self.cache[key] = cached
                return self._send_json(cached, 200)

            if pollutant == "PAHs":
                if not sub:
                    return self._send_json({"rows": [], "ef_file": os.path.basename(ef_path)}, 200)
                key = base_key + f"::sub::{sub}"
                cached = self.cache.get(key)
                if cached is None:
                    cached = extract_pahs_rows_for_sub(ef_path, sub)
                    self.cache[key] = cached
                return self._send_json(cached, 200)

            cached = self.cache.get(base_key)
            if cached is None:
                cached = extract_rows_generic(ef_path, pollutant)
                self.cache[base_key] = cached

        rows = cached.get("rows", [])

        def _match(row: dict, key: str, val: str) -> bool:
            if not val:
                return True
            return safe_str(row.get(key)) == val

        filtered = []
        for r in rows:
            if not _match(r, "sector", sector):
                continue
            if not _match(r, "types", types):
                continue
            if not _match(r, "fuel", fuel):
                continue
            if not _match(r, "fuel_subtypes", fuel_subtypes):
                continue
            if not _match(r, "tech", tech):
                continue
            if not _match(r, "unit", unit):
                continue
            filtered.append(r)

        out = dict(cached)
        out["ef_file"] = os.path.basename(ef_path)
        out["rows"] = filtered
        out["filters_applied"] = {
            "sector": sector,
            "types": types,
            "fuel": fuel,
            "fuel_subtypes": fuel_subtypes,
            "tech": tech,
            "unit": unit,
        }
        return self._send_json(out, 200)


def run():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-root", required=True, help="Path to project root (must contain EF/ and sources_mapping/EF_mapping.xlsx)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()

    cfg = project_paths(args.project_root)

    os.makedirs(cfg["CACHE_DIR"], exist_ok=True)
    os.makedirs(cfg["STATIC"], exist_ok=True)

    # Serve from WEBAPP root, so /static/... works correctly.
    os.chdir(cfg["WEBAPP"])

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.cfg = cfg
    httpd.cache = {}
    httpd.lock = threading.RLock()

    print(f"[OK] Serving webapp from: {cfg['WEBAPP']}")
    print(f"[OK] Static dir: {cfg['STATIC']}")
    print(f"[OK] Mapping: {cfg['ACTIVITY_STANDARD_MAP_PATH']}")
    print(f"[OK] EF dir: {cfg['EF_DIR']}")
    print(f"[OK] URL: http://{args.host}:{args.port}/")
    print("[OK] APIs: /api/meta  /api/hierarchy  /api/sub_pollutants  /api/scenario")
    httpd.serve_forever()


if __name__ == "__main__":
    run()