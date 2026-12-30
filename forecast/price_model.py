"""Portable price inference. Only load models selected in the price study."""

import json
from pathlib import Path

import numpy as np

MODEL = Path(__file__).with_name("price_model")


def load_manifest(directory=MODEL):
    return json.loads((directory / "manifest.json").read_text())


def predict(frame, manifest, directory=MODEL):
    if list(frame.columns) != manifest["columns"]:
        raise ValueError("Price feature schema mismatch")
    values = frame.to_numpy()
    predictions = []
    for key in manifest["components"]:
        if key == "sparse":
            linear = manifest["linear"]
            predictions.append(values @ linear["weights"] + linear["bias"])
        elif key == "lightgbm":
            from lightgbm import Booster

            tree = Booster(model_file=str(directory / "price.txt"))
            predictions.append(tree.predict(values, num_threads=2))
        elif key == "xgboost":
            from xgboost import Booster

            tree = Booster(model_file=str(directory / "price.ubj"))
            predictions.append(tree.inplace_predict(values))
        else:
            raise ValueError("Unknown price model")
    result = np.mean(predictions, axis=0).reshape(2, 72)
    if not np.isfinite(result).all():
        raise ValueError("Invalid price prediction")
    return result
