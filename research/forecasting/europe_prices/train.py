"""Compare both approaches, freeze validation choices and score the later dates once."""

import gzip
import json

import lightgbm as lgb
import numpy as np

from forecast.europe_prices.models import DIRECTORY, estimate, load
from forecast.europe_prices.weather import ZONES
from forecast.price_evaluation import NAIVE, assess

from .collect import CACHE


def fit(x, y, columns, shared):
    samples = lgb.Dataset(
        x.reshape(-1, len(columns)),
        label=y.ravel(),
        feature_name=columns,
        categorical_feature=["zone"],
    )
    settings = dict(
        objective="regression_l1",
        num_leaves=40 if shared else 18,
        min_data_in_leaf=90 if shared else 50,
        learning_rate=0.055,
        lambda_l2=4.0,
        num_threads=4,
        verbosity=-1,
        seed=42,
        deterministic=True,
        force_col_wise=True,
    )
    return lgb.train(settings, samples, num_boost_round=230 if shared else 155)


def run_models(x, y, scales, columns, train, evaluate):
    models = {}
    outputs = {}
    relative = y / scales[:, :, None]
    pool = fit(x[train], relative[train], columns, True)
    estimates = pool.predict(x[evaluate].reshape(-1, len(columns)), num_threads=4)
    outputs["shared"] = estimates.reshape(y[evaluate].shape) * scales[evaluate, :, None]
    models["shared"] = pool
    local = []
    for j, key in enumerate(ZONES):
        model = fit(x[train, j], relative[train, j], columns, False)
        models[key] = model
        estimates = model.predict(x[evaluate, j].reshape(-1, len(columns)), num_threads=4)
        local.append(estimates.reshape(-1, 72) * scales[evaluate, j, None])
    outputs["local"] = np.stack(local, axis=1)
    return models, outputs


def corrected_bound(gains):
    """Lower endpoint of a family-wise 95% paired circular block interval."""
    rng = np.random.default_rng(42)
    n = len(gains)
    starts = rng.integers(n, size=(30000, (n + 6) // 7))
    draws = ((starts[:, :, None] + np.arange(7)) % n).reshape(len(starts), -1)[:, :n]
    return np.quantile(gains[draws].mean(axis=1), 0.025 / len(ZONES))


def main():
    data = np.load(CACHE / "study.npz")
    x, y, scales, split = (data[k] for k in ("x", "y", "scales", "split"))
    columns = data["columns"].tolist()
    train, select, calibrate, test = [split == s for s in ("train", "select", "calibrate", "test")]
    report = dict(
        counts={str(k): int((split == k).sum()) for k in np.unique(split)},
        excluded=data["skipped"].tolist(),
        zones={},
    )
    _, tuning = run_models(x, y, scales, columns, train, select)
    for j, key in enumerate(ZONES):
        errors = {k: float(np.abs(p[:, j] - y[select, j]).mean()) for k, p in tuning.items()}
        report["zones"][key] = dict(validation=errors, winner=min(errors, key=errors.get))
    (CACHE / "selection.json").write_text(json.dumps(report, indent=2))
    print("Locked choices:", [(k, v["winner"]) for k, v in report["zones"].items()], flush=True)
    models, replay = run_models(x, y, scales, columns, train | select, calibrate | test)
    nt = int(test.sum())
    info = dict(version="eu-gfs-1", columns=columns, zones={})
    DIRECTORY.mkdir(exist_ok=True)
    for j, (key, result) in enumerate(report["zones"].items()):
        winner = result["winner"]
        export = "shared" if winner == "shared" else key
        actual = y[test, j]
        forecasts = {k: v[-nt:, j] for k, v in replay.items()}
        forecasts.update(
            {k: x[test, j, :, columns.index(k)] * scales[test, j, None] for k in NAIVE}
        )
        residual = np.abs(replay[winner][:-nt, j] - y[calibrate, j]) / scales[calibrate, j, None]
        widths = np.quantile(residual.reshape(-1, 3, 24), 0.8, axis=(0, 2), method="higher")
        result.update(assess(forecasts, actual, winner, widths * scales[test, j, None]))
        errors = np.abs(forecasts[winner] - actual)
        gains = (np.abs(forecasts[result["best"]] - actual) - errors).mean(axis=1)
        result["correctedLower"] = corrected_bound(gains)
        result["eligible"] = bool(nt >= 120 and result["passes"] and result["correctedLower"] > 0)
        release = result["eligible"] and key not in ("DK1", "DK2")
        result["released"] = release
        predicted = forecasts[winner][:, :24].argmin(axis=1)
        cost = actual[np.arange(nt), predicted]
        result["topThree"] = float((cost <= np.sort(actual[:, :24], axis=1)[:, 2]).mean())
        info["zones"][key] = dict(model=export, release=release, baseline=result["best"])
        dest = DIRECTORY / f"{export}.txt.gz"
        dest.write_bytes(gzip.compress(models[export].model_to_string().encode(), mtime=0))
        print(
            key,
            winner,
            "MAE",
            round(result["mae"][winner], 2),
            "gain",
            round(result["improvement"] * 100, 1),
            release,
            flush=True,
        )
    load.cache_clear()
    for j, key in enumerate(ZONES):
        predictions = np.array(
            [
                estimate(info, key, columns, frame, scale)
                for frame, scale in zip(x[test, j], scales[test, j], strict=True)
            ]
        )
        expected = replay[report["zones"][key]["winner"]][-nt:, j]
        np.testing.assert_allclose(predictions, expected, rtol=1e-8, atol=1e-8)
    (DIRECTORY / "manifest.json").write_text(json.dumps(info, indent=2) + "\n")
    (CACHE / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
