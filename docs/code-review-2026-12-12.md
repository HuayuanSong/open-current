# Open Current audit, 12 December 2026

**Publication is working again. Keep both wind models available and leave current wind ranges off.** The site stopped updating after the 9 December deployment. The model weights were intact. A recovery check compared the live archive with the wrong deployment. The next eight refresh attempts failed before publishing.

This review covers the [starting revision](https://github.com/HuayuanSong/open-current/tree/9cf6492), deployment history, the public files, the watchdog, the experiment records and local model exports. All times are UTC. The trial counts below are a 12 December snapshot. The linked live JSON files change as new readings arrive.

## Findings and repairs

| Severity | Observed failure | Resolution |
| --- | --- | --- |
| Critical | The snapshot stayed at 9 December 11:18 until 12 December 16:07. The last wind forecast expired on 11 December. | [Select the most recently completed successful run](https://github.com/HuayuanSong/open-current/commit/108dcec) for checkpoint and European feed imports. Keep both live checksum checks. |
| High | An existing European collection alert suppressed the later publication failure. Three recovery dispatches could not repair the checkpoint selection error. | [Separate the alert budgets](https://github.com/HuayuanSong/open-current/commit/dd37fa1) for publication and upstream failures. Preserve the recovery limit of three attempts and the 45-minute cooldown. |
| High | During recovery the wind panel had an expired issue labelled ready in its JSON, while a valid baseline wind forecast was available. | [Check issue age and horizon](https://github.com/HuayuanSong/open-current/commit/4ddf7ef). Show a valid previous-model outlook with its own ranges and download when necessary. Label expired issues and preserve the original comparison. Ignore older responses on refresh. |
| Medium | A code push could rebuild the snapshot from old Danish readings. A normal one-day European collection could leave a multi-day gap. | Fetch seven days of Danish readings on pushes. Add a seven-day recovery option to the [European collector](../.github/workflows/collect-europe.yml) and run it once. |
| Low | The original artifact integrity test failed after the forecasting lab landing page gained links to later studies. | [Keep the original README](https://github.com/HuayuanSong/open-current/commit/1c35288) alongside the living one. The original manifest, model files and hashes are unchanged. |

### Why publication stopped

[Run 48283793641](https://github.com/HuayuanSong/open-current/actions/runs/48283793641/attempts/2) was created before [run 48289480660](https://github.com/HuayuanSong/open-current/actions/runs/48289480660) but its second attempt finished at 11:20:56, after the other run finished at 11:17:20. The rerun appeared third in GitHub's list. The old code took the first result.

Both live files matched the rerun byte for byte. The SHA-256 prefixes were `1ef5a2d7769140` for the compressed state and `9e351083d71cb0` for the panel. Both differed from the first-listed run. The [last failed refresh](https://github.com/HuayuanSong/open-current/actions/runs/48968993050) therefore refused to risk rolling back issued forecasts.

The [first repair](https://github.com/HuayuanSong/open-current/actions/runs/48995151397) passed publication verification. The [next build](https://github.com/HuayuanSong/open-current/actions/runs/48996226923) restored it successfully and published both regions' wind forecasts. A separate local restore verified both deployments against their independent artifacts. The original archive and the recovered archive agreed on all shared issued records. Newly recovered measurements can fill observation history. No forecasts were created for missed issue times.

At 16:19 the deployed [watchdog](https://open-current-watchdog.naermad.workers.dev/status) saw the new snapshot, both wind issues, a reset attempt count and the active European collector. The alert regression test simulates a persistent source incident, a publication failure, recovery and a second independent failure. The check did not send a test notification to the owner.

## Published electricity data

The [16:22 recovery refresh](https://github.com/HuayuanSong/open-current/actions/runs/48996973632) imported the European collection completed at 16:20:47. The independent checkpoint matched the live forecast archive and panel again. All **34 public country files** matched a separate local import and normalization of the raw feeds byte for byte.

| Data checked | Before the seven-day European import | After import |
| --- | ---: | ---: |
| Generation rows | 9,107 | 14,017 |
| Exchange rows | 11,867 | 17,860 |
| Price rows across distinct zones | 8,331 | 11,505 |
| Generation or flow series with an internal gap over one hour | 66 | 4 |
| Median age of latest generation reading at snapshot time | 435 min | 157 min |

The remaining gaps over one hour were in generation for Ireland, the UK, Cyprus and the Netherlands. These counts describe the spacing between successive samples. They exclude feeds with no data and delays after the last sample. The recovered snapshot had 910 generation rows with an incomplete total and no feed normalization errors. Each Danish power and CO₂ series contained 2,014 five-minute readings through 16:15, with one internal gap.

The 34-country check compared the index with the last rows of each country file, checked time order, uniqueness, retention, generation component sums excluding storage, share bounds, signed exchanges and price intervals. The Danish check reconciled reported generation and exchanges with calculated load. A missing component stayed missing. All 15 configured price zones had a price for the current interval. Prices are wholesale day-ahead prices.

The [seven-day import](https://github.com/HuayuanSong/open-current/actions/runs/48995154436) supplied 81 of 83 expected files. All 81 passed local checksum, license and timestamp checks. Energy-Charts returned 404 for national generation in Denmark and cross-border flows in Cyprus. Regional Energinet readings remain available. Treat a fresh collection as a receipt time and inspect the timestamp on each series. North Macedonia and Montenegro still had generation readings more than a day old.

## Forecast audit

### Reproduction and data timing

- Rebuilt all six October holdout predictions from nine saved family predictions and frozen weights by lead band. The largest difference from the saved blend was below 0.0005 MW. Mean absolute error (MAE) was **345.7 / 91.2 MW** for wind, **81.4 / 31.6 MW** for solar and **181.2 / 65.8 MW** for demand, West / East. The [original experiment](../research/forecasting/v2/RESULTS.md) covers 13 dates per area with overlapping horizons. It cannot certify year-round performance or the newer wind model.
- Replayed the [16:18 wind issue](https://github.com/HuayuanSong/open-current/actions/runs/48996226923) locally from its saved arrays and raw sources. The recorded hashes, weather feature matrices and recent-wind correction inputs matched. The largest absolute difference across 96 hourly values was **0.0013 MW** in West and **0.00036 MW** in East. A repeat for the 16:22 issue also reproduced all 96 values within 0.002 MW. Each issued record was identical in the public panel, archive and evidence artifact. All 600 retained wind record hashes verified.
- Two Open-Meteo requests timed out during that issue. Input evidence showed the 06:00 ECMWF and 12:00 DMI runs, with DMI contributing only in West. Recent wind measurements ended at 16:05. The 16:22 issue had no source errors and used measurements through 16:10. The solar and demand ensemble retained its daily weather policy. The [weather-only replay](../research/forecasting/weather_refresh/README.md) and [input experiments](../research/forecasting/v3/RESULTS.md) show that newer inputs can help some targets and hurt others.
- The [demand explanations](../research/forecasting/uncertainty/README.md) describe one LightGBM component. The component parity and stability checks passed. Its attributions cannot explain the entire ensemble or establish causation.

### 13 December wind model review

Replayed the [frozen eligibility rules](../forecast/wind_model_review.py) without writing a decision. A second calculation paired the first current issue with the latest previous issue available by that time, then checked each of the 48 observed hour ends. Both calculations agreed.

| Region | Previous MAE | Current MAE | Reduction | 1–6 h, previous → current | 7–24 h | 25–48 h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| West (DK1) | 449.3 MW | 401.6 MW | 10.6% | 275.0 → 206.2 | 430.3 → 388.7 | 507.2 → 460.1 |
| East (DK2) | 123.8 MW | 118.3 MW | 4.5% | 62.9 → 58.2 | 107.8 → 114.6 | 151.1 → 136.0 |

Of 408 planned reference hours, the previous model issued on time for 314 and the current model for 312 in each region. Only 311 could be paired in the required order. That ceiling is below the **327 required** even if every observation were available. Two missing Energinet readings reduced the sample to **250 complete pairs** per region covering 403 distinct observed hours. The [27 November 22:55 gap](https://api.energidataservice.dk/dataset/ElectricityProdex5MinRealtime?start=2026-11-27T23:00&end=2026-11-28T00:00&limit=100) affected 47 pairs and the [9 December 07:40 gap](https://api.energidataservice.dk/dataset/ElectricityProdex5MinRealtime?start=2026-12-09T08:30&end=2026-12-09T08:55&limit=100) affected 14. The API query windows use Copenhagen local time.

West had lower average error on 13 of 13 represented issue dates. East had lower error on 8 of 13. Dropping each date in turn gave reductions of 9.9–11.4% in West and 3.6–5.5% in East. These sensitivity checks are descriptive. The overlapping errors are correlated, and missed dates can differ systematically from scored dates. East also missed the 5% overall threshold and exceeded the permitted regression at 7–24 hours. **Keep the previous model available in both regions.** The [official report](https://huayuansong.github.io/open-current/data/wind-model-review.json) is scheduled to freeze at the first successful review on or after 13 December 00:00.

The seven-day display answers a different question. At 16:22 it included partial horizons from 52 pairs covering 137 distinct hours, with previous → current MAE of 509.5 → 468.0 MW in West and 104.7 → 86.6 MW in East. The outage reduced this sample. The comparison above requires complete horizons in the fixed trial window.

### Trials and uncertainty

| Study | Evidence available on 12 December | Assessment |
| --- | --- | --- |
| [Daily challenger](../forecast/trial/README.md) | 27 of 42 issues, 21 complete for each primary series. The requirement was 34 issues. | The coverage target is unreachable. The primary candidate also raised East solar MAE by 42.4% on the scored sample. |
| [Weather refit](../research/forecasting/weather_retrain/README.md) | Verified 58 attempt artifacts. 56 were outside the issue window, two issued and one was complete. The trial planned 112 origins. | Insufficient evidence. For future trials, measure on-time issue coverage before committing to narrow scheduling windows. |
| [First-hour West](../research/forecasting/wind_refinement/README.md#west-denmark-first-hour-trial) | 316 paired hours. Public MAE 62.7 MW, recent-level hold 75.5 MW, partial-hour estimate 74.5 MW. | Keep the published first-hour method. |
| [Wind corrections](../research/forecasting/wind_update/README.md) | 376 complete issues across 18 days against the original baseline. The corrected ranges covered 56.4% in West and 48.0% in East. | The 20 December review requires 21 days. Both range checks failed. The comparison uses a different baseline from the public wind review. |
| [Short-term challenger](../research/forecasting/wind_refinement/README.md) | Across 79 six-hour buckets on 22 days, West MAE rose from 208.7 to 223.0 MW and East from 67.4 to 78.3 MW. | Reject this change on the available evidence. |
| [Chronos-3 West](../research/forecasting/chronos3_west/README.md) | Six artifacts yielded five unique on-time pairs. Three had full observations, nine slots had been missed, 42 were still ahead. | The minimum is 45 of 56. Continue collecting. Three complete cases cannot justify changing live forecasts. |

**Wind ranges.** The [original calibration check](../research/forecasting/fresh_wind/README.md) covered only 35.2% / 54.2% against an 80% target. The newer prospective range study had 49 matched six-hour buckets on 14 dates. In West, signed and power-scaled ranges passed the study's coverage, score and width tests, with 77.1% and 86.8% overall coverage. In East, no alternative passed all three. Two West candidates emerged from several comparisons at the minimum evaluation duration. Choose one West method before a fresh confirmation period and report coverage by forecast lead. Keep the public model and its calibration thresholds unchanged meanwhile.

At the 16:22 check, the existing demand ranges covered 80.3% of recently scored West outcomes and 72.0% in East. Daylight solar covered 76.6% and 88.1%. The interface already warns about recent undercoverage. These seven-day numbers count repeated forecast hours and exclude periods with no issued forecast.

## Verification and operational limits

- Passed 166 Python application tests, 25 browser-model tests and 25 watchdog tests, including a Workers runtime restart and concurrent checks. Another 30 repository research tests covered the original experiments, v2 integrity, isolated TinyTimeMixer preprocessing, v3 timing and Chronos-3. Model parity checks ran on CPU with pinned local weights. No training or model promotion was needed.
- The live browser suite exercised the map, zoom and pan, time slider, prices, six forecast series, downloads, comparisons, ranges, delayed and missing data, and 19 regression cases at widths from 390 to 1440 pixels. Simulated failures used browser interception.
- The [restore selector](../scripts/workflow_runs.py) considers the last 100 successful main-branch runs. An unusually old rerun or a deployment that updates Pages but fails verification still warrants checking the independent artifact. Checkpoints expire after seven days. Recover within that window and verify the **following** refresh too. Never discard the digest comparison to make a run green.
- The watchdog limits automated retries. GitHub notification delivery depends on user settings. The [watchdog runbook](../watchdog/README.md) records the current token renewal deadline as 30 January 2027 at 23:00 UTC. No credentials were changed.
- The checks cover individual deployments and the available evidence. They cannot establish future uptime, equal freshness across CDN edges, or year-round forecast quality.
