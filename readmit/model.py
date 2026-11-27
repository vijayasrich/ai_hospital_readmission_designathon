"""Inference wrapper: probability, tier, percentile and explainable drivers."""
from __future__ import annotations

import joblib
import numpy as np
import pandas as pd

from . import config, impute
from .explain import attach_impact, build_drivers
from .features import MODEL_FEATURES, prepare

_CACHE: dict[str, "RiskModel"] = {}


class RiskModel:
    def __init__(self, booster, meta: dict):
        self.booster = booster
        self.meta = meta
        self.high_thr: float = meta["high_threshold"]
        self.med_thr: float = meta["medium_threshold"]
        self._ref = np.asarray(meta["reference_quantiles"])

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path=config.MODEL_PATH) -> "RiskModel":
        key = str(path)
        if key not in _CACHE:
            blob = joblib.load(path)
            _CACHE[key] = cls(blob["booster"], blob["meta"])
        return _CACHE[key]

    # ------------------------------------------------------------------ helpers
    def tier(self, p: float) -> str:
        return "High" if p >= self.high_thr else "Medium" if p >= self.med_thr else "Low"

    def percentile(self, p: np.ndarray) -> np.ndarray:
        """Percentile (0-100) of ``p`` against the validation score distribution."""
        grid = np.linspace(0, 100, len(self._ref))
        return np.interp(p, self._ref, grid)

    # ------------------------------------------------------------------ scoring
    def score(self, raw: pd.DataFrame, with_drivers: bool = True) -> pd.DataFrame:
        """Score a raw (UCI-schema) frame.

        Returns a frame aligned with ``raw`` containing the cleaned raw columns, the model
        features (prefixed ``f_``), ``risk_prob``, ``risk_pct``, ``risk_tier`` and
        ``drivers`` (list of dicts).
        """
        cleaned, feats = prepare(raw)
        prob = self.booster.predict(feats)
        res = cleaned.copy()
        res["risk_prob"] = prob
        res["risk_pct"] = self.percentile(prob)
        res["risk_tier"] = [self.tier(p) for p in prob]
        res["imputed"] = impute.imputed_lists(cleaned) if impute.load_rules() else [[] for _ in range(len(cleaned))]
        for c in MODEL_FEATURES:
            res[f"f_{c}"] = feats[c].astype(object) if str(feats[c].dtype) == "category" else feats[c]

        if with_drivers:
            contrib = self.booster.predict(feats, pred_contrib=True)[:, :-1]
            drivers = []
            for i in range(len(feats)):
                row = {c: (feats[c].iloc[i]) for c in MODEL_FEATURES}
                d = build_drivers(row, contrib[i], MODEL_FEATURES)
                drivers.append(attach_impact(d, float(prob[i])))
            res["drivers"] = drivers
        return res
