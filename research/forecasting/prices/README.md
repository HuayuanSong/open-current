# Danish wholesale prices

[Open the price panel](https://huayuansong.github.io/open-current/?forecast=price#forecasts) · [Study design](PROTOCOL.md) · [Original results](results.json) · [Follow-up results](relative-results.json)

**The public outlook shows published auction prices.** Each point averages all four quarter-hours starting at the indicated UTC hour. Missing quarters leave a gap. The prices exclude network charges, taxes and supplier fees. The chart and download keep zero and negative prices.

**Forecast vs actual** shows the newest trial forecast with any matched hours. An estimate appears here only once a later auction has set the corresponding delivery price. A delivery hour may still be in the future when its price is known. The panel reports mean absolute error for that issue's matched hours. The full trial separately scores every lead, including forecasts made on different days for the same delivery hour.

## What we tested

Inputs come from [Bundesnetzagentur | SMARD.de](https://www.smard.de/home/datennutzung) and [Open-Meteo's archived ECMWF forecasts](https://open-meteo.com/en/docs/single-runs-api). The daily replay uses the 00 UTC forecast at six locations, local calendar features and the last 168 hours of published prices in DK1 and DK2. The first target is local midnight after the end of tomorrow's delivery day, followed by 71 more elapsed hours. This is a harder test than counting already published hours as predictions.

The archive contains 712 eligible dates starting in January 2025, including 451 for training, 57 for selection, 87 for range calibration and 117 for testing. We omitted overlapping windows at the boundaries and excluded 11 June 2026 for incomplete weather inputs. Historical availability by 12:15 UTC is assumed. The replay cannot reconstruct publication delays or all data revisions. The test dates run from 1 September through 26 December 2026. Each region has 8,424 forecast-hour pairs, with overlapping delivery times.

### Mean absolute error in EUR/MWh

Lower is better. The first seven rows and the fixed-level blend were evaluated using the original design. The last row is a diagnostic follow-up using the same dates.

| Method | West (DK1) | East (DK2) |
| --- | ---: | ---: |
| Repeat last 24 hours | 63.31 | 66.45 |
| Same time last week | 81.90 | 83.84 |
| Median of seven daily profiles | 62.64 | 64.89 |
| Sparse autoregression with weather and calendar inputs | 65.64 | 66.76 |
| LightGBM | 75.78 | 79.19 |
| XGBoost | 65.12 | 66.61 |
| Chronos-2, zero-shot, prices only | 54.79 | 56.52 |
| Fixed-level blend selected on April–May | 66.71 | 69.02 |
| **Follow-up blend scaled to recent prices** | **42.15** | **42.66** |

The initial blend averaged the sparse regression and both tree models. It won the spring comparison with €23.16/MWh MAE but underestimated the shift in price levels. Chronos-2 performed better overall in autumn but lost to the seven-day median in the final 24 hours in both regions.

The follow-up divides each region's prices by its own preceding week's 75th percentile, floored at €40/MWh, then converts predictions back to EUR/MWh. This reduced errors by 32.7% in DK1 and 34.3% in DK2 versus the seven-day median on those same dates. The change was prompted by those results, so these numbers are exploratory. In a separate November 2025–March 2026 replay with an earlier training cutoff, improvements were 14.6% and 12.4%. Both earlier confidence intervals included zero. The 80% target ranges covered only 68.7% and 69.1% of day-three outcomes in the autumn replay.

## Prospective check

GitHub Actions uses the existing archived weather and auction feeds. No extra API or inference service is required. After 12:15 UTC the scorer waits for complete inputs, stopping before noon in Copenhagen on the next day. Each daily issue freezes the original model and baseline values. The first later published price for each hour is retained. The next refresh restores these records from the successful Pages checkpoint.

The public [research archive](https://huayuansong.github.io/open-current/data/forecast-state.json.gz) includes the raw trial under `priceTrial`. Only published prices and matched comparisons enter the browser payload. The review uses the first 60 complete issues across 70 daily opportunities, with seven days for delayed outcomes. It requires a 5% or larger MAE reduction in both zones over their best simple baseline, no worse error than the strongest simple baseline in each 24-hour band, and a positive lower bound on improvement in a paired seven-origin block bootstrap. Each zone's ranges also need 75–85% coverage in every band. A final report is recorded in `priceTrial.final`. No review result automatically changes the public forecast.

## Reproduce locally

Use Python 3.12 and the packages pinned in [the serving environment](../../../forecast/requirements-main.txt). From the repository root, run the commands below. The data collectors reuse local caches. A fresh backfill can take a while and the price models are re-exported by the final command.

```sh
python -m research.forecasting.prices.collect
python -m research.forecasting.prices.weather
python -m research.forecasting.prices.prepare
python -m research.forecasting.prices.foundation
python -m research.forecasting.prices.train
python -m research.forecasting.prices.relative
```

The pinned [Chronos-2 revision](../chronos_model.json) runs on CPU. The evaluation reports go into `.cache/price-study/`. The relative model export checks predictions against the training implementation on all 117 final dates. Live scoring uses native LightGBM and XGBoost models plus linear coefficients from [the export directory](../../../forecast/price_model).
