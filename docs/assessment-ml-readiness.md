# Assessment data and valuation readiness

The December 2026 assessment export has useful residential features. It describes one observation date and cannot support leakage-safe historical valuation by itself. Use market transaction prices as supervised labels only after validating transaction codes and timing. Sheriff dispositions, bids and auction prices are distinct from ordinary arm’s-length transactions. [County transaction dataset and validation documentation](https://data.wprdc.org/dataset/real-estate-sales) · [Assessment user guide](https://data.wprdc.org/dataset/property-assessments/resource/cc4bafd2-25b6-41d7-83aa-d16bc211b020)

| Review area | Implication |
| --- | --- |
| Candidate predictors | Living area, lot area, year built, rooms, bedrooms, bath counts, stories, style, condition, grade, heating and documented use. Age must be computed at the feature observation or transaction prediction date. |
| Applicability | Dwelling coverage is high among nonvacant residential parcels, but legitimate blanks occur on vacant and commercial classes. Half baths and garage fields warrant separate checks. Validate zero codes and outliers before deriving indicators. |
| Encoding | Municipality, neighborhood, street and school codes are text categories. Grade and condition may have a defined order. Preserve unknown codes, and fit any target encoding on training folds only. |
| Redundancy | Total and component assessments, total rooms and bedrooms, related quality ratings, and neighborhood and municipality are correlated. Review definitions and redundancy before feature selection. |
| Leakage | The latest and previous sale fields, transaction dates, reassessments and appeals can expose transaction information. Base-year appraised and assessed values can encode later corrections. Prefer excluding prices and official valuation fields from the first model baseline. |
| Geography | Build spatially blocked validation and report errors across municipalities and coverage groups. Raw geography can encode differences in data availability and disinvestment. Parcel ID is a join key, not a numeric predictor. |
| Temporal change | A current building row can reflect post-sale renovation, demolition, subdivision or classification changes. Retain as-of dated snapshots and join features only when known by the prediction date. `ASOFDATE` is the run date, and `TAXYEAR` is a tax year. Neither supplies a per-feature change date. |
| Labels | Use the county's separate transaction history and validation codes. Group deed parcels and review invalid or nonmarket examples before analysis. Reporting delays and resales require time-aware splits and checks. |

Verified archive resources are selected 2016, 2017, 2019 and 2020 data in the assessment package. Archive contents and point-in-time join availability need validation. Start retaining every new verified release. For past modeling, use audited observations genuinely available by the cutoff and quantify survivorship from parcel changes and missing chronology. A time-stamped permitted building changes source and county parcel boundaries can improve validation and geography. No model or model accuracy was produced.
