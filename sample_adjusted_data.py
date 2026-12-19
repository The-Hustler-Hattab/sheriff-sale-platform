import pandas as pd
df = pd.read_csv(
    "data/reports/transactions/price-adjustments/"
    "20261215T010622Z-31469eb3/private/adjusted-sales.csv"
)
print(df.columns.tolist())
sample = df[["sale_date", "nominal", "hpi_price"]].copy()
sample = sample.dropna()
sample["adjustment_factor"] = (
    sample["hpi_price"] / sample["nominal"]
).round(6)
sample = sample[
    ["sale_date", "nominal", "adjustment_factor", "hpi_price"]
]
print(sample.sample(10, random_state=42).to_string(index=False))
print("Total eligible sales:", len(df))
print("FHFA adjusted sales:", df["hpi_price"].notna().sum())
print("Unavailable adjustments:", df["hpi_price"].isna().sum())
