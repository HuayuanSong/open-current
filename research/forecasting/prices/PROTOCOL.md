# Danish day-ahead price experiment

Plan fixed before fitting on 30 December 2026. Target the hourly arithmetic mean
of four Danish wholesale auction prices in EUR/MWh. Each daily replay assumes
the 00 UTC ECMWF run and the next delivery day's prices are available by 12:15 UTC.
Use only the 168 hourly prices before the end of that published delivery day.
Predict the next 72 unpublished hours from local midnight, in elapsed UTC hours.
At display time use only the part inside a rolling 72-hour window. No fitting
against future deliveries, revisions to input weather, or simulated live scores.
Historical availability is assumed. The actual service must see complete inputs.

Use daily runs from Jan 2025 through 26 Dec 2026. Training through March 2026,
selection on April–May, refit through May, range calibration on June–August,
then one final September–December test. Purge windows straddling a split and
require a complete history, target and weather run. Exclude the last four
pre-boundary origins from each fitting/calibration block to account for the
delivery lag. Archive only actual issues for comparison in production.

Compare repeating yesterday's published profile, last week and the median
of the last seven daily profiles. Test an electricity-specific sparse
autoregression with calendar and weather inputs, LightGBM, XGBoost, their
equal three-model average and zero-shot Chronos-2 (price history only,
independent origins). Choose a deployable tabular model by lowest mean
absolute error across both zones on validation. Chronos is a research reference.
Use absolute residuals by zone and 24-hour lead band for 80% target ranges.

For an experimental public price outlook require at least 60 final test origins,
at least 5% lower MAE in each area than the best simple baseline there, no worse
MAE in any day band than its best simple baseline, and a positive lower bound
for the MAE improvement over the best overall naive method per area (paired
7-origin block bootstrap, 95% interval). Publish bands only where test coverage
is within 5 percentage points of target in each lead band. Otherwise keep
them internal. Show performance against newly published prices separately.

## Follow-up after the first experiment

The fixed-level blend failed. Given the change in price levels, try the same
blend with all input and target prices divided by the zone's prior seven-day
75th percentile (floor €40/MWh). Reuse the original training and calibration
windows, including the scale for residuals. Also replay a second period
with training through July 2025, calibration August–October, testing November
2025–March 2026. Purge four origins before each cutoff. These earlier dates
were used for training in the first experiment. Both checks are exploratory.
Any promising replacement needs new, prospectively issued outcomes.

Keep the first 60 complete prospective origins with the same model version.
Use the same criteria as above for the first review, with at least 60 of the
first 70 scheduled days matched. Count an origin once all 72 hours in both
zones are known. Compare with all three stored simple forecasts. A review
does not automatically enable predictions on the website.
