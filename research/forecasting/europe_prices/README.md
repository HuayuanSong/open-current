# European wholesale price outlook

[Interactive 72-hour map](https://huayuansong.github.io/open-current/#prices) · [Evaluation design](PROTOCOL.md) · [Full results](results.json) · [Selected models](../../../forecast/europe_prices/models/manifest.json)

The map shows the current hour and the next 71 hours. It uses auction results where available and marks later estimates with dashes. A model never fills a gap in a published delivery day. Values are hourly wholesale prices in EUR/MWh before network charges, supplier fees and taxes. The markers represent bidding zones, including regional markets in Denmark, Sweden, Italy and Norway.

## Results

A shared model won validation in ten zones. Local models won in five. The selection for each zone was locked before the final test. Both approaches use LightGBM with absolute-error loss. The table shows mean absolute error in EUR/MWh on 179 daily origins from 1 July through 26 December 2026. **Lower is better.** Each origin has 72 genuinely out-of-window delivery hours. Overlapping delivery hours are counted for each issue. The last column compares the validation choice with the strongest of three simple methods in each market.

| Area | Selected | Shared MAE | Local MAE | Best simple MAE | Error reduction |
| --- | --- | ---: | ---: | ---: | ---: |
| DE-LU | Shared | 32.03 | 32.31 | 48.34 | 33.7% |
| BE | Shared | 30.26 | 30.75 | 44.91 | 32.6% |
| DK1 | Shared | 33.26 | 33.15 | 51.71 | 35.7% |
| DK2 | Shared | 33.43 | 34.54 | 52.91 | 36.8% |
| FR | Shared | 31.21 | 34.33 | 47.88 | 34.8% |
| NL | Shared | 31.19 | 31.20 | 44.52 | 29.9% |
| NO2 | Shared | 20.78 | 21.36 | 29.90 | 30.5% |
| AT | Local | 28.10 | 28.93 | 37.99 | 23.8% |
| PL | Local | 41.85 | 44.54 | 53.71 | 17.1% |
| SE4 | Shared | 39.99 | 41.38 | 59.57 | 32.9% |
| CH | Local | 20.80 | 20.29 | 28.85 | 29.7% |
| CZ | Local | 30.65 | 31.78 | 43.53 | 27.0% |
| IT-North | Shared | 18.01 | 17.26 | 22.00 | 18.1% |
| SI | Shared | 29.53 | 29.23 | 39.39 | 25.0% |
| HU | Local | 36.04 | 35.35 | 46.12 | 23.3% |

All 15 passed the numerical historical checks. Only the 13 additional markets publish estimates. DK1 and DK2 retain their [separate Danish study](../prices/README.md) because its development already used autumn prices. The European comparison also archives the two new Danish candidates separately.

The baselines repeat the last published 24-hour profile, take the same hour one week earlier or use the median of seven daily profiles. The chosen model had to reduce overall error by at least 5%, match or beat the best baseline for each 24-hour band and show positive improvement at the lower end of a paired block bootstrap interval. The study also applied a Bonferroni correction across 15 zones using 30,000 resamples of seven consecutive origins. These retrospective results come from one market period. Market coupling means zones share price shocks. The test does not establish year-round accuracy or guarantee the cheapest hour.

## Inputs and timing

- [Bundesnetzagentur | SMARD.de](https://www.smard.de/home/datennutzung) supplied the price history. The training export has 71,136 quarter-hour timestamps per area including both daylight-saving transitions. Hourly prices require all four quarters. Earlier hourly auction values can appear repeatedly in the source. The live feed uses the existing Energy-Charts and SMARD pipeline.
- [Open-Meteo Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) supplies GFS forecasts of wind at 100 m, temperature at 2 m and solar radiation for [38 sample locations](../../../forecast/europe_prices/zones.json). Six cover Germany and five cover France. The models use regional means, dispersion, wind power proxies, German weather features and neighbouring market averages. Site selection is approximate. No verified population or installed capacity weights were available for all markets.
- The daily run starts after 12:15 UTC when the following delivery day is fully published. It uses the 168 hours preceding the first unknown delivery hour and forecasts 72 elapsed hours from that local midnight. Weather leads of two to five days are rounded up from 00 UTC on the issue date for each valid hour. Radiation uses the end of each hour. This uses historical forecasts rather than realised weather. Historical input availability and revision times cannot be reconstructed perfectly.
- Each market's prices are scaled by its recent 75th percentile with a €40/MWh floor. The features include local calendar effects, recent price levels, daily and weekly profiles, weather and neighbouring prices. The shared model includes a categorical zone identifier.
- The chronological split had 361 training, 86 selection, 87 calibration and 179 test origins. Training and selection were combined for the final fit. Four origins before each boundary were removed. The calibration diagnostics are recorded separately. No price prediction ranges are displayed.

## Operations

The existing Pages refresh runs the [scorer](../../../forecast/europe_prices/service.py) after recovery of published prices. One batched weather request normally covers the daily issue. Missing inputs delay the affected forecasts. Successful issues remain fixed through later runs. Estimates expire at the next local noon and return when fresh inputs are complete. Published auctions remain visible independently of weather availability.

The public compressed research archive keeps 90 days under `europePriceTrial` alongside the existing Danish archive. The first later auction outcome is recorded for each prediction. Once a zone has 24 matched forecast hours the map reports the live mean absolute error for the retained sample. This includes all 72 model leads, even hours beyond the rolling map window. Source and model versions are available in [the repository](../../../forecast/europe_prices).

## Reproduce

From the repository root with Python 3.12 and [the pinned forecast dependencies](../../../forecast/requirements-main.txt), run the following. The non-commercial backfill caches data in `.cache/eu-prices` and paces its requests. The training command writes the selected model exports and verifies their predictions for every test origin.

```sh
python -m research.forecasting.europe_prices.collect
python -m research.forecasting.europe_prices.prepare
python -m research.forecasting.europe_prices.train
```

The generated report is `.cache/eu-prices/results.json`. Model selection and training run locally. Only inference and evaluation run on GitHub Actions. No new API key is needed.
