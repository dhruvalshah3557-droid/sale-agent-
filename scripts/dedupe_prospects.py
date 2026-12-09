"""Find duplicate / near-duplicate prospects with splink (DuckDB-backed).

Duplicate prospects cause double-sends, skewed metrics and messy sheet sync.
This builds fuzzy clusters on the master sheet, writes a review report, and
(with --apply) writes a de-duplicated COPY. It never overwrites the master
unless you pass --write-master.

    python scripts/dedupe_prospects.py                 # report only
    python scripts/dedupe_prospects.py --limit 3000    # quick sample test
    python scripts/dedupe_prospects.py --apply         # write data/prospects_deduped.csv
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHEET = PROJECT_ROOT / "data" / "prospects_sheet.csv"
REPORT = PROJECT_ROOT / "data" / "dedupe_report.csv"
DEDUPED = PROJECT_ROOT / "data" / "prospects_deduped.csv"

FREE_DOM = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
            "icloud.com", "aol.com", "msn.com", "gmaail.com"}


def _norm_name(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\b(toko|toko mas|shop|store|jewelry|jewellery|jeweler|jeweller|"
               r"gold|silver|diamond|company|co|ltd|inc|the|and)\b", " ", s)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def load(limit: int = 0) -> pd.DataFrame:
    rows = list(pd.read_csv(SHEET, dtype=str, keep_default_na=False).to_dict("records"))
    if limit:
        rows = rows[:limit]
    df = pd.DataFrame(rows)
    email = df.get("email address", pd.Series([""] * len(df))).fillna("")
    df["email"] = email.str.strip().str.lower()
    df["company"] = df.get("company name", pd.Series([""] * len(df))).fillna("")
    df["country"] = df.get("country", pd.Series([""] * len(df))).fillna("")
    df["phone"] = df.get("contact number", pd.Series([""] * len(df))).fillna("")
    df["website"] = df.get("website", pd.Series([""] * len(df))).fillna("")
    df["sr"] = df.get("sr no", pd.Series(range(len(df)))).fillna("")
    df["name_norm"] = df["company"].map(_norm_name)
    df["name4"] = df["name_norm"].str[:4]
    df["domain"] = df["email"].map(lambda e: e.split("@")[-1] if "@" in e else "")
    df["phone_digits"] = df["phone"].map(lambda p: re.sub(r"\D", "", p or "")[-10:])
    df["unique_id"] = [str(i) for i in range(len(df))]
    return df.reset_index(drop=True)


def fallback_exact_dupes(df: pd.DataFrame) -> pd.DataFrame:
    """Always-available safety net: identical emails and identical names+country."""
    out = []
    dup_email = df[df["email"].ne("") & df.duplicated("email", keep=False)]
    for _, r in dup_email.iterrows():
        out.append({"cluster_id": "email:" + r["email"], "sr": r["sr"],
                    "company": r["company"], "email": r["email"],
                    "country": r["country"], "reason": "same email"})
    key = df["name_norm"] + "|" + df["country"].str.lower()
    dup_name = df[key.ne("|") & key.duplicated(keep=False)].assign(_k=key)
    for _, r in dup_name.iterrows():
        out.append({"cluster_id": "name:" + str(r["_k"]), "sr": r["sr"],
                    "company": r["company"], "email": r["email"],
                    "country": r["country"], "reason": "same name+country"})
    return pd.DataFrame(out)


def splink_clusters(df: pd.DataFrame) -> pd.DataFrame:
    from splink import DuckDBAPI, Linker, SettingsCreator, block_on
    import splink.comparison_library as cl

    settings = SettingsCreator(
        link_type="dedupe_only",
        unique_id_column_name="unique_id",
        comparisons=[
            cl.JaroWinklerAtThresholds("name_norm", [0.95, 0.88]),
            cl.ExactMatch("email"),
            cl.ExactMatch("phone_digits"),
            cl.ExactMatch("domain"),
        ],
        blocking_rules_to_generate_predictions=[
            block_on("name4"),
            block_on("domain"),
            block_on("phone_digits"),
            block_on("email"),
        ],
        retain_matching_columns=True,
        additional_columns_to_retain=["sr", "company", "email", "country"],
    )
    db_api = DuckDBAPI()
    sdf = db_api.register(df, dataset_display_name="prospects")
    linker = Linker(sdf, settings)
    linker.training.estimate_u_using_random_sampling(max_pairs=1e6)
    for rule in (block_on("name4"), block_on("domain")):
        try:
            linker.training.estimate_parameters_using_expectation_maximisation(rule)
        except Exception:
            pass
    preds = linker.inference.predict(threshold_match_probability=0.85)
    clusters = linker.clustering.cluster_pairwise_predictions_at_threshold(
        preds, threshold_match_probability=0.85)
    out = clusters.as_pandas_dataframe()
    out = out[["cluster_id", "sr", "company", "email", "country"]]
    # Keep only genuinely multi-row clusters; singletons are not duplicates.
    sizes = out.groupby("cluster_id")["sr"].transform("size")
    return out[sizes > 1].reset_index(drop=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Dedupe prospects with splink")
    ap.add_argument("--limit", type=int, default=0, help="rows to sample (0 = all)")
    ap.add_argument("--apply", action="store_true",
                    help="write a de-duplicated COPY to data/prospects_deduped.csv")
    ap.add_argument("--write-master", action="store_true",
                    help="overwrite prospects_sheet.csv (implies --apply)")
    args = ap.parse_args()

    df = load(args.limit)
    print(f"Loaded {len(df)} rows.")

    clusters = pd.DataFrame()
    try:
        clusters = splink_clusters(df)
        print(f"splink: {clusters['cluster_id'].nunique()} clusters, "
              f"{len(clusters)} rows in multi-row clusters.")
    except Exception as exc:
        print(f"splink unavailable/failed ({type(exc).__name__}: {exc}); "
              f"using exact-dupe fallback.")

    exact = fallback_exact_dupes(df)
    parts = [d for d in (clusters, exact) if not d.empty]
    report = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        columns=["cluster_id", "sr", "company", "email", "country", "reason"])
    report.to_csv(REPORT, index=False)
    print(f"Report -> {REPORT} ({len(report)} rows in duplicate groups)")

    if args.apply or args.write_master:
        # Safe policy: never merge distinct branches. Drop only (1) exact
        # duplicate emails, keeping the most complete row, and (2) rows with no
        # email that merely repeat a company we already hold with an email.
        cols = ["sr no", "person name", "company name", "country", "city",
                "address", "email address", "contact number", "instagram", "website"]
        for c in cols:
            if c not in df.columns:
                df[c] = ""
        work = df.copy()
        work["_hasweb"] = work["website"].astype(str).str.strip().ne("")
        work["_filled"] = (work[["company", "country", "phone", "website", "email"]]
                           .astype(str).apply(lambda r: sum(1 for x in r if x), axis=1))
        with_email = work[work["email"].ne("")]
        no_email = work[work["email"].eq("")]
        kept = with_email.sort_values(["_hasweb", "_filled"], ascending=False)\
                         .drop_duplicates("email", keep="first")
        kept_keys = set(zip(kept["name_norm"], kept["country"].str.lower()))
        keep_empty = ~no_email.apply(
            lambda r: bool(r["name_norm"])
            and (r["name_norm"], str(r["country"]).lower()) in kept_keys, axis=1)
        clean = pd.concat([kept, no_email[keep_empty]])
        clean = clean.sort_values(
            "sr", key=lambda s: pd.to_numeric(s, errors="coerce"), na_position="last")
        removed_email = len(with_email) - len(kept)
        removed_empty = int((~keep_empty).sum())
        target = SHEET if args.write_master else DEDUPED
        tmp = target.with_suffix(target.suffix + ".tmp")
        clean[cols].to_csv(tmp, index=False)
        tmp.replace(target)  # atomic: never leave a half-written master
        print(f"Removed {removed_email} exact-email dupes + {removed_empty} "
              f"empty-email copies; wrote {len(clean)} rows -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
