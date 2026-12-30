"""Diagnostic follow-up after the original model failed. No live promotion."""

import json

import numpy as np
import pandas as pd

from forecast.price_evaluation import NAIVE, assess
from forecast.price_features import AREAS
from forecast.price_model import load_manifest, predict

from .collect import CACHE
from .train import evaluate, export, fit


def experiment(raw, train, calibration, test, save=False):
    inputs = raw["scaled_x"]
    names = raw["names"].tolist()
    scales = raw["scales"][:, :, None]
    y = raw["y"] / scales
    models = fit(inputs, y, train)
    estimates = evaluate(models, inputs[test])["blend"]
    cal = evaluate(models, inputs[calibration])["blend"]
    predictions = {"relative": estimates * scales[test]}
    for key in NAIVE:
        predictions[key] = raw["x"][test, :, names.index(key)].reshape(y[test].shape)
    widths, report = (
        {},
        dict(train=int(train.sum()), calibration=int(calibration.sum()), test=int(test.sum())),
    )
    for i, area in enumerate(AREAS):
        residuals = np.abs(cal[:, i] - y[calibration, i]).reshape(-1, 3, 24)
        width = np.quantile(residuals, 0.80, axis=(0, 2), method="higher")
        widths[area] = width.tolist()
        report[area] = assess(
            {k: v[:, i] for k, v in predictions.items()},
            raw["y"][test, i],
            "relative",
            width * scales[test, i],
        )
    if save:
        export("blend", models, names, widths, version="dk-relative-1")
        manifest = load_manifest()
        for row, expected in zip(inputs[test], estimates):
            np.testing.assert_allclose(
                predict(pd.DataFrame(row, columns=names), manifest), expected, rtol=1e-6, atol=1e-5
            )
    return report


if __name__ == "__main__":
    data = np.load(CACHE / "study.npz")
    days, split = data["dates"], data["split"]
    result = {
        "early": experiment(
            data,
            days < "2025-07-28",
            (days >= "2025-08-01") & (days < "2025-10-28"),
            (days >= "2025-11-01") & (days < "2026-03-28"),
        ),
        "late": experiment(
            data,
            np.isin(split, ["train", "select"]),
            split == "calibrate",
            split == "test",
            save=True,
        ),
    }
    (CACHE / "relative.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
