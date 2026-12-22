# West Denmark wind bias trial

[View trial runs](https://github.com/HuayuanSong/open-current/actions/workflows/west-wind-bias.yml) · [Frozen source](https://github.com/HuayuanSong/open-current/tree/west-wind-bias-v1/research/forecasting/west_wind_bias)

Can a fixed correction for recent underprediction improve the 48-hour DK1 wind outlook? This independent workflow compares four forecasts on the same hours. It can read successful Open Current publications and save its own Actions artifacts. It has no deployment permissions. [The earlier Chronos trial](../chronos3_west/README.md) runs separately.

| Forecast | Calculation |
|---|---|
| `public` | Issued DK1 wind forecast from `fresh-wind-2026-11-18` |
| `corrected` | Public forecast plus the fixed offset for each lead |
| `blend` | 75% public forecast plus 25% Chronos-3 Tiny using the same archived inputs |
| `correctedBlend` | Blend plus the same fixed offset for each lead |

The [December 13 snapshot](https://github.com/HuayuanSong/open-current/actions/runs/49045028198) supplied 250 complete reference hours following the [public comparison rules](../fresh_wind/README.md#13-december-public-model-review). We froze the median observed minus forecast power across all predictions in each band. [The offsets](calibration.json) add 83.67 MW at 1–6 hours, 232.80 MW at 7–24 hours and 181.97 MW at 25–48 hours. They stay fixed, including in calm weather. The exploratory December 13–18 replay helped select this approach and is excluded from prospective scoring.

## Collection and decision

- The trial covers 112 reference times, every six hours from **22 December 2026 at 09:00 UTC** through **19 January 2027 at 03:00 UTC**. The four daily times avoid the earlier trial's 12:00 and 23:00 UTC slots.
- Each successful publication can supply a checksummed input file and model record. The pinned CPU inference code calculates the blend. The first valid artifact per slot counts. All four predictions must be saved before the end of the first target hour. Missed forecasts stay missing. The trial excludes diagnostic records and requires the original model version and inference fingerprint.
- Each comparison needs all 48 DK1 readings from the public Energinet archive, retrieved at least 15 minutes after the hour ended. Every arm uses identical outcomes. Reports count distinct target hours because forecasts overlap.
- The minimum is **90 complete comparisons**. The trial's on-time issuance rate must be within five percentage points of the compatible public forecast's rate over 112 slots. Each candidate must reduce overall mean absolute error by at least **5%** against the public forecast. No lead band may have more than 5% higher mean absolute error. Reports include signed error (forecast minus observed) and the 95th percentile of absolute error.
- The first successful publication with mature observations from **21 January 2027 at 03:15 UTC** can trigger the final report. Automatic retries run through January 23. The workflow retains predictions, the review and its supporting evidence for 90 days. Qualifying results go to manual review. These thresholds guide decisions and do not establish statistical significance. Production stays unchanged.

## Inspect and reproduce

In [Actions](https://github.com/HuayuanSong/open-current/actions/workflows/west-wind-bias.yml), **Run workflow → review** creates an interim report. **Smoke** replays a historical fixture excluded from scoring. The workflow uses the tag `west-wind-bias-v1`. Its standard-library review can also run locally with an authenticated GitHub CLI while the 35-day public issue archive still covers the trial.

```sh
python -m unittest research.forecasting.west_wind_bias.test_trial
export RUNNER_TEMP="$(mktemp -d)"
GITHUB_OUTPUT="$RUNNER_TEMP/output" GITHUB_RUN_ID=local GITHUB_RUN_ATTEMPT=1 \
  python -m research.forecasting.west_wind_bias.workflow review
```

To reproduce the offsets using the project Python environment, extract `forecast-state.json.gz` from the December 13 run's `public-wind-model-review` artifact. The calibration script checks the original file digest and verifies the published error.

```sh
python -m research.forecasting.west_wind_bias.calibrate /path/to/forecast-state.json.gz
```
