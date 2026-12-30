"""Independent, univariate Chronos-2 price baseline. No clipping of negative prices."""

import json
import os
from pathlib import Path

import numpy as np

from .collect import CACHE

os.environ["HF_HOME"] = str(CACHE.parent / "forecasting/huggingface")
import torch
from chronos import Chronos2Pipeline


def main():
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    model = json.loads((Path(__file__).parents[1] / "chronos_model.json").read_text())
    pipeline = Chronos2Pipeline.from_pretrained(
        model["model"], revision=model["revision"], device_map="cpu", torch_dtype=torch.float32
    )
    raw = np.load(CACHE / "study.npz")
    forecasts = np.full(raw["y"].shape, np.nan)
    history = raw["past"].astype("float32")
    indices = np.flatnonzero(raw["split"] != "train")
    for start in range(0, len(indices), 32):
        ix = indices[start : start + 32]
        inputs = [row for day in history[ix] for row in day]
        result = pipeline.predict_quantiles(
            inputs,
            prediction_length=72,
            quantile_levels=[0.5],
            context_length=168,
            batch_size=64,
            cross_learning=False,
        )[0]
        forecasts[ix] = torch.stack(result).numpy().reshape(len(ix), 2, 72)
        print(f"{start + len(ix)}/{len(indices)}", flush=True)
    np.savez(CACHE / "chronos.npz", dates=raw["dates"], predictions=forecasts)


if __name__ == "__main__":
    main()
