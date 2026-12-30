"""Common decision criteria for the retrospective and prospective price studies."""

import numpy as np

NAIVE = ["day_1", "week", "median"]


def interval(gain):
    """Paired, circular, seven-origin block bootstrap of mean error reduction."""
    rng = np.random.default_rng(42)
    n = len(gain)
    starts = rng.integers(0, n, size=(5000, (n + 6) // 7))
    draws = ((starts[:, :, None] + np.arange(7)) % n).reshape(5000, -1)[:, :n]
    return np.quantile(gain[draws].mean(axis=1), [0.025, 0.975])


def assess(predictions, actual, model, half_widths):
    """One area at a time. Input shapes are (origins, 72) and (origins, 3)."""
    errors = {
        key: np.abs(prediction - actual).reshape(-1, 3, 24)
        for key, prediction in predictions.items()
    }
    mae = {key: values.mean() for key, values in errors.items()}
    leads = {key: values.mean(axis=(0, 2)) for key, values in errors.items()}
    best = min(NAIVE, key=mae.get)
    gain = (errors[best] - errors[model]).mean(axis=(1, 2))
    ci = interval(gain)
    improvement = 1 - mae[model] / mae[best] if mae[best] else 0
    eligible = (
        len(actual) >= 60
        and improvement >= 0.05
        and ci[0] > 0
        and (leads[model] <= np.min([leads[key] for key in NAIVE], axis=0)).all()
    )
    coverage = (errors[model] <= half_widths[:, :, None]).mean(axis=(0, 2))
    return dict(
        mae=mae,
        leads={k: v.tolist() for k, v in leads.items()},
        best=best,
        improvement=improvement,
        interval=ci.tolist(),
        coverage=coverage.tolist(),
        passes=bool(eligible),
        rangesPass=bool(((coverage >= 0.75) & (coverage <= 0.85)).all()),
    )
