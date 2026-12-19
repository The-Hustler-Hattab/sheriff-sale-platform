# Sale validation and market eligibility

The county specifically identifies code H as a common shared-price multi-lot exclusion. Its resource dictionary describes sale validity as a revisable assessment of whether the price represented market value. A historical catalog lists the county validation dictionary CSV as resource 5144e253-2613-46eb-9379-3f6a65a360bc. The original WPRDC CSV returned HTTP 404 on December 13, 2026. The current package has no separate validation dictionary file. The eligibility crosswalk is provisional. [County dataset guidance](https://data.wprdc.org/dataset/real-estate-sales) · [Historical catalog entry](https://data.amerigeoss.org/dataset/allegheny-county-property-sale-transactions)

| Observed pair | Combined rows | Treatment |
|---|---:|---|
| 0 / VALID SALE | 101,538 | Candidate for market analysis, subject to instrument, consideration, date, ID and deed checks |
| 3 / LOVE AND AFFECTION SALE | 105,547 | Related-party exclusion |
| H / MULTI-PARCEL SALE | 68,002 | Exclude individual price attribution |
| 14 / TIME ON MARKET (INSUFF/EXCESS) | 45,746 | Withhold from eligible cohort |
| 36 / QUIT CLAIM | 40,204 | Withhold from eligible cohort |
| 9 / OTHER INVALID SALES INDICATED | 31,016 | Exclude |
| 99 / CORRECTIVE DEED / DUPLICATE SALE | 16,919 | Preserve correction evidence and exclude this transfer |
| AA / SALE NOT ANALYZED | 16,383 | Review |
| 1 / SHERIFF SALE | 15,192 | Distressed transfer outside the market cohort |

`codes.csv` lists every observed pair by decision and frequency. A positive price alone cannot establish market validity. The preview requires both the valid code and description, usable dates, positive nonnominal consideration and a single attributable parcel/reference. It evaluates the instrument independently. Explicit bundles, related-party, distress and corrective transfers are excluded. Unclassified transfers stay in review unless a separate exclusion applies. The primary reason follows the precedence in the event flags. `quality.csv` includes all flags, and `decisions.csv` reconciles mutually exclusive primary outcomes by sale year and municipality.

