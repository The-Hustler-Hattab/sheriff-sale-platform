# Time, geography and nominal price

Phase 3.5 now implements separate quarterly FHFA and CPI adjustments on frozen Phase 3.4 eligibility. See [the implemented methodology](transaction-price-adjustment.md) and [measured results](transaction-phase-3-5-summary.md). The discussion below records the earlier Phase 3.1 planning context; its monthly-reference proposal is superseded by the complete-calendar-quarter method.

All Phase 3.1 dollar values use the consideration recorded for the sale. The county trend tables include sample sizes by year and municipality. A shift toward larger houses or different municipalities can move the county median even if prices for comparable homes are stable. Recording delays and ongoing classification reviews also affect the recent tail.

For a future purchasing-power comparison, choose a documented CPI series, geography, frequency and reference month. Convert using the reference index divided by the sale-month index, preserving nominal dollars, series ID and vintage. CPI measures a consumer basket. The result would express a sale in constant purchasing-power dollars. [BLS CPI](https://www.bls.gov/cpi/)

A geographically appropriate FHFA house-price index addresses movement in housing prices. Check Pittsburgh metro coverage, loan and housing-type coverage, frequency and revisions before choosing a series. Applying that index answers a different question from general purchasing power. [FHFA House Price Index](https://www.fhfa.gov/data/hpi)

Local repeat sales could estimate time change from multiple eligible transfers of the same property. The combined release has 12,370 parcels with multiple eligible sales. Check intervening construction, splits, unit identity, deed grouping and temporal feature availability before treating them as comparable pairs. Selection into repeat sales can change the mix.

Calendar-period and geographic controls in a later observational model can separate part of the time and location variation from square footage. Predefine the study population, age of area evidence, clustered parcel handling and out-of-time evaluation first. Phase 3.1 estimates no index, coefficient or causal effect.

