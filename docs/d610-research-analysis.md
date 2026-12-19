# D610 research analysis: Phase 3.6 and Phase 4.1–4.2

The five-year maximum assessment age, latest eligible pre-listing sale per parcel, nominal sale price and simple intercept-plus-area OLS were specified before regression. The sample has 59 properties. The resulting statistical relationship is an association, not an estimate of a causal effect.

Run from the repository root using the installed `dev` and `assessments` dependency groups:

```powershell
uv run sheriff-pipeline transactions research-analysis --evidence data/reports/transactions/capstone-backfill/20261215T013744Z-e72082d2 --output data/reports/transactions/d610-research/phase36-41-42
```

This command reads verified local evidence only and does not connect to PostgreSQL. Use a second empty output directory to compare `manifest.json` and output hashes for offline replay. The report records package versions and the frozen source hashes. Existing prior-phase source evidence, selection rules and limitations are described in [Phase 3.1B](transaction-phase-3-1b.md), [Phase 3.4](transaction-phase-3-4-summary.md), and [Phase 3.5](transaction-phase-3-5-summary.md).

The output directory contains a pseudonymous `research-data.csv`, dictionary, funnel, descriptive statistics, OLS summary/CSV/JSON, diagnostic and influence tables, IQR outlier flags, sensitivity models, publication-resolution charts, methodology/findings and screenshot checklist. The exported research data omits exact dates, addresses, names, case numbers and raw parcel IDs. Pseudonyms, sale year, prices and area can still be linkable; store it privately.

Conventional OLS estimated $26.08 per square foot (95% CI −$13.68 to $65.83, p=0.1943, R²=0.0294). HC3 slope CI was −$12.63 to $64.78, p=0.1826. The analysis fails to reject the zero-slope null at 0.05. This does not establish absence of a relationship. RESET p=0.0401 and Shapiro–Wilk p=0.00345 qualify conventional inference; Breusch–Pagan p=0.213 does not prove constant variance. Two Cook's-distance, four leverage and one externally studentized-residual flags were recorded, with possible overlap and no automatic exclusion. Geographic or temporal dependence remains possible.

Only the Middle Atlantic adjusted model has a smaller matched sample (52 rather than 59); its nominal comparator uses those same 52 observations. Missing adjusted values never exclude an otherwise eligible nominal observation. Advanced valuation models, comparable selection and deployment remain deferred.
