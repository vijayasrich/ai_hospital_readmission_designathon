"""Train the 30-day readmission model.

Usage:  python -m readmit.train

Design choices
--------------
* Target: ``readmitted == '<30'`` (readmission within 30 days of discharge).
* One index encounter per patient (the first) so no patient appears in more than one split.
* Encounters ending in death / hospice are removed (readmission is not applicable).
* LightGBM (native categorical handling + exact TreeSHAP contributions) is compared with a
  logistic-regression baseline.  Thresholds for High / Medium / Low tiers are fixed on the
  validation split and evaluated on a held-out test split.
"""
from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from . import config, impute
from .features import (CATEGORICAL_FEATURES, EXCLUDED_DISPOSITIONS, MODEL_FEATURES, NUMERIC_FEATURES,
                       build_features, clean_raw)
from .model import RiskModel


def load_training_frame() -> pd.DataFrame:
    df = pd.read_csv(config.RAW_CSV, low_memory=False)
    df = df[~df["discharge_disposition_id"].isin(EXCLUDED_DISPOSITIONS)]
    df = df.sort_values("encounter_id").drop_duplicates("patient_nbr", keep="first")
    return df.reset_index(drop=True)


def tier_report(y: np.ndarray, p: np.ndarray, high_thr: float, med_thr: float) -> dict:
    tiers = np.where(p >= high_thr, "High", np.where(p >= med_thr, "Medium", "Low"))
    base = float(y.mean())
    rep = {}
    for t in ("High", "Medium", "Low"):
        m = tiers == t
        rep[t] = {
            "patients": int(m.sum()),
            "share_of_patients": float(m.mean()),
            "readmission_rate": float(y[m].mean()) if m.any() else 0.0,
            "share_of_all_readmissions": float(y[m].sum() / max(y.sum(), 1)),
            "lift_vs_average": float(y[m].mean() / base) if m.any() and base > 0 else 0.0,
        }
    return rep


def group_report(df: pd.DataFrame, y: np.ndarray, p: np.ndarray, col: str, min_n: int = 200) -> list[dict]:
    rows = []
    for g, idx in df.groupby(col, observed=True).groups.items():
        pos = df.index.get_indexer(idx)
        if len(pos) < min_n or len(set(y[pos])) < 2:
            continue
        rows.append({"group": str(g), "n": int(len(pos)), "readmission_rate": float(y[pos].mean()),
                     "mean_predicted": float(p[pos].mean()), "auc": float(roc_auc_score(y[pos], p[pos]))})
    return rows


def main() -> dict:
    print("Loading data ...")
    df = load_training_frame()
    cleaned = clean_raw(df)
    y = (df["readmitted"] == "<30").astype(int).to_numpy()
    print(f"  {len(df):,} index encounters, readmission rate {y.mean():.3%}")

    idx = np.arange(len(df))
    tr_idx, tmp_idx = train_test_split(idx, test_size=0.30, stratify=y, random_state=config.RANDOM_STATE)
    va_idx, te_idx = train_test_split(tmp_idx, test_size=0.50, stratify=y[tmp_idx], random_state=config.RANDOM_STATE)

    # Missing-value handling: learn rules on the training split only, then encode every row with them.
    missing = impute.missing_summary(cleaned)
    impute.save_rules(impute.fit(cleaned.iloc[tr_idx]))
    print("  missing / non-informative before imputation: " + ", ".join(f"{k} {v:.0%}" for k, v in missing.items()))
    X = build_features(cleaned)
    Xtr, Xva, Xte = X.iloc[tr_idx], X.iloc[va_idx], X.iloc[te_idx]
    ytr, yva, yte = y[tr_idx], y[va_idx], y[te_idx]

    # ---------------------------------------------------------------- baseline
    pre = ColumnTransformer([
        ("num", StandardScaler(), NUMERIC_FEATURES),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES),
    ])
    lr = make_pipeline(pre, LogisticRegression(max_iter=2000, C=0.5))
    lr.fit(Xtr.assign(**{c: Xtr[c].astype(str) for c in CATEGORICAL_FEATURES}), ytr)
    lr_te = lr.predict_proba(Xte.assign(**{c: Xte[c].astype(str) for c in CATEGORICAL_FEATURES}))[:, 1]
    lr_auc = roc_auc_score(yte, lr_te)
    print(f"  baseline logistic regression test AUC = {lr_auc:.4f}")

    # ---------------------------------------------------------------- LightGBM
    clf = lgb.LGBMClassifier(
        n_estimators=1500, learning_rate=0.02, num_leaves=15, min_child_samples=60,
        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=5.0,
        cat_smooth=20, min_data_per_group=100, random_state=config.RANDOM_STATE, verbose=-1,
    )
    clf.fit(Xtr, ytr, eval_X=Xva, eval_y=yva, eval_metric="auc",
            callbacks=[lgb.early_stopping(100, verbose=False)])
    booster = clf.booster_
    p_va, p_te = booster.predict(Xva), booster.predict(Xte)

    auc, pr = roc_auc_score(yte, p_te), average_precision_score(yte, p_te)
    brier = brier_score_loss(yte, p_te)
    print(f"  LightGBM  test AUC = {auc:.4f}  PR-AUC = {pr:.4f}  Brier = {brier:.4f}  (best iter {clf.best_iteration_})")

    high_thr = float(np.quantile(p_va, config.HIGH_TIER_QUANTILE))
    med_thr = float(np.quantile(p_va, config.MEDIUM_TIER_QUANTILE))
    tiers = tier_report(yte, p_te, high_thr, med_thr)
    for t, r in tiers.items():
        print(f"  {t:<6} {r['share_of_patients']:.0%} of patients  readmit rate {r['readmission_rate']:.1%}  "
              f"captures {r['share_of_all_readmissions']:.0%} of readmissions")

    # Calibration (deciles on test)
    bins = pd.qcut(p_te, 10, duplicates="drop")
    calib = (pd.DataFrame({"p": p_te, "y": yte, "bin": bins}).groupby("bin", observed=True)
             .agg(mean_predicted=("p", "mean"), observed=("y", "mean"), n=("y", "size")).reset_index(drop=True))

    # Global importance (mean |SHAP| over test sample)
    contrib = booster.predict(Xte.sample(min(3000, len(Xte)), random_state=1), pred_contrib=True)[:, :-1]
    imp = pd.Series(np.abs(contrib).mean(axis=0), index=MODEL_FEATURES).sort_values(ascending=False)

    te_df = cleaned.iloc[te_idx].copy()
    te_df["age_group"] = te_df["age"]
    fairness = {
        "gender": group_report(te_df.reset_index(drop=True), yte, p_te, "gender"),
        "race": group_report(te_df.reset_index(drop=True), yte, p_te, "race"),
        "age": group_report(te_df.reset_index(drop=True), yte, p_te, "age_group"),
    }

    meta = {
        "high_threshold": high_thr,
        "medium_threshold": med_thr,
        "reference_quantiles": [float(q) for q in np.quantile(p_va, np.linspace(0, 1, 201))],
        "features": MODEL_FEATURES,
        "best_iteration": int(clf.best_iteration_),
    }
    joblib.dump({"booster": booster, "meta": meta}, config.MODEL_PATH)

    pd.DataFrame({"encounter_id": df.iloc[te_idx]["encounter_id"].to_numpy()}).to_csv(config.HOLDOUT_IDS_PATH, index=False)

    metrics = {
        "dataset": {"index_encounters": int(len(df)), "readmission_rate": float(y.mean()),
                    "train": int(len(tr_idx)), "validation": int(len(va_idx)), "test": int(len(te_idx))},
        "lightgbm": {"auc": float(auc), "pr_auc": float(pr), "brier": float(brier)},
        "logistic_baseline": {"auc": float(lr_auc)},
        "tiers": tiers,
        "thresholds": {"high": high_thr, "medium": med_thr},
        "calibration": calib.to_dict(orient="records"),
        "feature_importance": [{"feature": k, "mean_abs_shap": float(v)} for k, v in imp.items()],
        "fairness": fairness,
        "missing_before_imputation": missing,
    }
    config.METRICS_PATH.write_text(json.dumps(metrics, indent=2))

    # Sanity check: reload through the inference wrapper
    RiskModel.load(config.MODEL_PATH)
    print(f"Saved model -> {config.MODEL_PATH}")
    return metrics


if __name__ == "__main__":
    main()
