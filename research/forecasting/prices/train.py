"""Locked comparison, calibration and export. Run after prepare and foundation."""

import json

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.linear_model import Lasso
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

from forecast.price_evaluation import NAIVE, assess
from forecast.price_features import AREAS, HOURS
from forecast.price_model import MODEL, load_manifest, predict

from .collect import CACHE

COMPONENTS = ["sparse", "lightgbm", "xgboost"]


def fit(x, y, mask):
    models = {
        "sparse": make_pipeline(StandardScaler(), Lasso(alpha=0.1, max_iter=3000)),
        "lightgbm": LGBMRegressor(
            n_estimators=175,
            num_leaves=24,
            min_child_samples=80,
            learning_rate=0.055,
            reg_lambda=4,
            n_jobs=4,
            verbosity=-1,
            random_state=42,
            objective="regression_l1",
        ),
        "xgboost": XGBRegressor(
            n_estimators=150,
            max_depth=6,
            min_child_weight=40,
            learning_rate=0.05,
            tree_method="hist",
            n_jobs=4,
            random_state=42,
        ),
    }
    inputs = x[mask].reshape(-1, x.shape[-1])
    targets = y[mask].ravel()
    for model in models.values():
        model.fit(inputs, targets)
    return models


def evaluate(models, x):
    inputs = x.reshape(-1, x.shape[-1])
    estimates = {
        name: model.predict(inputs).reshape(len(x), 2, HOURS) for name, model in models.items()
    }
    estimates["blend"] = np.mean(list(estimates.values()), axis=0)
    return estimates


def export(winner, models, names, widths, version="dk-price-1"):
    manifest = dict(
        version=version,
        columns=names,
        widths=widths,
        components=COMPONENTS if winner == "blend" else [winner],
    )
    MODEL.mkdir(exist_ok=True)
    for name in manifest["components"]:
        model = models[name]
        if name == "sparse":
            scaler, lasso = model.steps[0][1], model.steps[1][1]
            weights = lasso.coef_ / scaler.scale_
            manifest["linear"] = dict(
                weights=weights.tolist(), bias=lasso.intercept_ - weights @ scaler.mean_
            )
        elif name == "xgboost":
            model.get_booster().save_model(MODEL / "price.ubj")
        else:
            model.booster_.save_model(str(MODEL / "price.txt"))
    (MODEL / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    raw = np.load(CACHE / "study.npz")
    other = np.load(CACHE / "chronos.npz")
    np.testing.assert_array_equal(raw["dates"], other["dates"])
    x, y, names = raw["x"], raw["y"], raw["names"].tolist()
    split = raw["split"]
    train, select, calibration, test = [
        split == k for k in ("train", "select", "calibrate", "test")
    ]
    candidates = evaluate(fit(x, y, train), x[select])
    scores = {k: np.abs(y[select] - v).mean() for k, v in candidates.items()}
    winner = min(scores, key=scores.get)
    print("Selection:", scores, "Winner:", winner, flush=True)
    models = fit(x, y, train | select)
    cal = evaluate(models, x[calibration])[winner]
    predictions = evaluate(models, x[test])
    predictions["chronos"] = other["predictions"][test]
    for name in NAIVE:
        predictions[name] = x[test, :, names.index(name)].reshape(y[test].shape)
    report = dict(
        origins={k: int((split == k).sum()) for k in np.unique(split)},
        selection=scores,
        winner=winner,
        zones={},
    )
    widths = {}
    release = test.sum() >= 60
    for i, area in enumerate(AREAS):
        residuals = np.abs(cal[:, i] - y[calibration, i]).reshape(-1, 3, 24)
        width = np.quantile(residuals, 0.80, axis=(0, 2), method="higher")
        result = assess(
            {k: v[:, i] for k, v in predictions.items()}, y[test, i], winner, width[None, :]
        )
        release &= result["passes"]
        widths[area] = width.tolist() if result["rangesPass"] else [None] * 3
        report["zones"][area] = dict(result, halfWidth=width.tolist())
    report["released"] = bool(release)
    (CACHE / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(report)
    if not release:
        return
    export(winner, models, names, widths)
    manifest = load_manifest()
    for row, expected in zip(x[test], predictions[winner]):
        np.testing.assert_allclose(
            predict(pd.DataFrame(row, columns=names), manifest), expected, rtol=1e-6, atol=1e-5
        )


if __name__ == "__main__":
    main()
