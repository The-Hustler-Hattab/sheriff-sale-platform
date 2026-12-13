# Assessment feature mapping

Availability and completeness reflect the complete November 30, 2026 snapshot. Combinations show the completeness of each listed source field in order. Derived attributes need validated rules and may have lower coverage. Examples come from the official dictionary. [Source field definitions](assessment-data-dictionary.md) · [Model readiness](assessment-ml-readiness.md)

## Property identity

| Desired feature | Availability and official fields | Type and example | Complete | Normalized name | Website use and source limitation | Valuation use |
| --- | --- | --- | --- | --- | --- | --- |
| Parcel ID | `PARID` (Parcel Identification Number) | text · 0023S00162000000 / 1468J00244000000 | 100.00% | `parcel_id` | Primary key and source links | Join key only |
| Alternate parcel ID | `ALT_ID` (Alternate Parcel Identification Number) | text · 9910X00529000000 | 4.46% | `legacy_parcel_id` | Historical evidence | Join candidate only, nonunique |
| Property address | `PROPERTYHOUSENUM` (Property Location House Number) / `PROPERTYFRACTION` (Property Location House Number Fraction) / `PROPERTYADDRESS` (Property Location Street Name) / `PROPERTYUNIT` (Property Location Unit Number) | text · 514 / 69 / text · -73 / text · E OHIO ST / STROUSS RD / text · — | 100.00% / 2.28% / 99.98% / 1.63% | `situs_address` | Compose source street line and unit | Geocoding and candidate analysis with validation |
| House number | `PROPERTYHOUSENUM` (Property Location House Number) | text · 514 / 69 | 100.00% | `house_number` | Address display, can be zero | Join evidence, not an ordinal feature |
| Street name | `PROPERTYADDRESS` (Property Location Street Name) | text · E OHIO ST / STROUSS RD | 99.98% | `street_name` | Display street including direction and suffix | Encode carefully or derive validated location |
| Street suffix | `PROPERTYADDRESS` (Property Location Street Name) | text · E OHIO ST / STROUSS RD | 99.98% | `street_suffix` | Embedded in street text | Parse only in a derived representation |
| City | `PROPERTYCITY` (Property Location City Name) | text · PITTSBURGH / IMPERIAL | 100.00% | `city` | Postal city display | Geography category |
| State | `PROPERTYSTATE` (Property Location State Name) | text · PA / PA | 100.00% | `state` | Confirm situs | Likely constant |
| ZIP code | `PROPERTYZIP` (Property Location Zip code, first 5 digits) | text · 15212 / 15126 | 100.00% | `postal_code` | Filter and address check | Geography category, ZIP+4 review |
| Municipality | `MUNIDESC` (Municipality Name) | text · 23rd Ward - PITTSBURGH / Findlay | 100.00% | `municipality_name` | Display county municipality or ward | Geography category |
| Municipality code | `MUNICODE` (Municipality Code (Tax District)) | text · 123 / 910 | 100.00% | `municipality_code` | Stable text filter where verified | Geography category |
| School district | `SCHOOLCODE` (School District Code) / `SCHOOLDESC` (School District Name) | text · 47 / 43 / text · City Of Pittsburgh / West Allegheny | 100.00% / 100.00% | `school_district` | Display and filter | Geographic and fairness review |
| Neighborhood | `NEIGHCODE` (Neighborhood Number) / `NEIGHDESC` (Neighborhood Name) | text · 51C51 / 91004 / text · PITTSBURGH URBAN / 91004 | 100.00% / 99.84% | `assessment_neighborhood` | County assessment neighborhood | Encode from dated source |
| Census tract | Absent as a verified source field | — | — | `census_tract` | External boundary join | Potential spatial validation strata |
| Latitude | Absent as a verified source field | — | — | `latitude` | External boundary or centroid join | Spatial validation |
| Longitude | Absent as a verified source field | — | — | `longitude` | External boundary or centroid join | Spatial validation |

## Physical characteristics

| Desired feature | Availability and official fields | Type and example | Complete | Normalized name | Website use and source limitation | Valuation use |
| --- | --- | --- | --- | --- | --- | --- |
| Bedrooms | `BEDROOMS` (Dwelling - Bedrooms) | numeric · 3 / 2 | 76.81% | `bedroom_count` | Dwelling detail | Useful subject to field timing |
| Full bathrooms | `FULLBATHS` (Dwelling - Full Baths) | numeric · 1 / 1 | 76.80% | `full_bath_count` | Dwelling detail | Useful, count separately |
| Half bathrooms | `HALFBATHS` (Dwelling - Half Baths) | numeric · 0 / 0 | 76.00% | `half_bath_count` | Dwelling detail | Useful, preserve zero versus missing |
| Total rooms | `TOTALROOMS` (Dwelling - Total Rooms) | numeric · 7 / 4 | 76.80% | `room_count` | Dwelling detail | Correlated with area and bedrooms |
| Finished living area | `FINISHEDLIVINGAREA` (Dwelling - Total Square Feet of Living Area) | numeric · 766 / 660 | 76.82% | `finished_living_area_sqft` | Residential surface area | Strong potential predictor |
| Building square footage | Absent as a verified source field | — | — | `building_gross_area_sqft` | Finished living area has a narrower definition | Separate source if gross area is needed |
| Lot square footage | `LOTAREA` (Sum of Area of Land) | numeric · 1621 / 9215797 | 100.00% | `lot_area_sqft` | Plot size | Potentially skewed, validate units |
| Acreage | `LOTAREA` (Sum of Area of Land) | numeric · 1621 / 9215797 | 100.00% | `lot_area_acres` | Derived after verifying square feet | Use a single size unit |
| Number of stories | `STORIES` (Dwelling - Number of Stories) | numeric · 2 / 1 | 76.81% | `stories` | Dwelling detail, fractions allowed | Numeric or categorized |
| Year built | `YEARBLT` (Dwelling - Year Built) | numeric · 1980 / 1979 | 76.82% | `year_built` | Show year and availability | Derive age at a recorded observation |
| Effective age | Absent as a verified source field | — | — | `effective_age` | Requires dated effective-age evidence | Year built is insufficient |
| Number of residential units | Absent as a verified source field | — | — | `residential_units` | Use code has coarse categories only | Requires a verified unit count |

## Building characteristics

| Desired feature | Availability and official fields | Type and example | Complete | Normalized name | Website use and source limitation | Valuation use |
| --- | --- | --- | --- | --- | --- | --- |
| Building style | `STYLE` (Dwelling - Architectural Style) / `STYLEDESC` (Dwelling - Architectural Style Description) | text · 9 / M1 / text · TOWNHOUSE / MANUFACTURED | 76.81% / 76.81% | `building_style` | Display county style | Categorical |
| Building grade | `GRADE` (Dwelling - Grade) / `GRADEDESC` (Dwelling - Grade Description) | text · C / D+ / text · AVERAGE / BELOW AVERAGE + | 76.81% / 76.81% | `construction_grade` | Explain county grade | Ordinal only after code verification |
| Building condition | `CONDITION` (Dwelling - Condition) / `CONDITIONDESC` (Dwelling - Condition Description) / `CDU` (Dwelling - CDU) / `CDUDESC` (Dwelling - CDU Description) | text · 3 / 5 / text · AVERAGE / POOR / text · AV / PR / text · AVERAGE / POOR | 76.80% / 76.80% / 76.80% / 76.80% | `building_condition` | Distinguish condition from composite CDU | Redundancy and time review |
| Construction type | Absent as a verified source field | — | — | `construction_type` | Exterior finish and style are related fields | Do not substitute finishes for structural system |
| Exterior finish | `EXTERIORFINISH` (Dwelling - Exterior Wall code) / `EXTFINISH_DESC` (Dwelling - Exterior Wall Description) | text · 1 / 1 / text · Frame / Frame | 76.81% / 76.81% | `exterior_finish` | Show dominant recorded finish | Categorical |
| Foundation type | Absent as a verified source field | — | — | `foundation_type` | Basement data are narrower | Requires another source |
| Roof type | `ROOF` (Dwelling - Roof) / `ROOFDESC` (Dwelling - Roof Description) | text · 1 / 3 / text · SHINGLE / METAL | 76.68% / 76.68% | `roof_type` | Dwelling characteristics | Categorical |
| Heating system | `HEATINGCOOLING` (Dwelling - Heating Cooling) / `HEATINGCOOLINGDESC` (Dwelling - Heating Cooling Description) | text · 2 / 2 / text · Central Heat / Central Heat | 76.78% / 76.78% | `heating_cooling` | Combined county label | Use a verified code map |
| Cooling system | `HEATINGCOOLING` (Dwelling - Heating Cooling) / `HEATINGCOOLINGDESC` (Dwelling - Heating Cooling Description) | text · 2 / 2 / text · Central Heat / Central Heat | 76.78% / 76.78% | `heating_cooling` | Combined county label | Use a verified code map |
| Central air | `HEATINGCOOLING` (Dwelling - Heating Cooling) / `HEATINGCOOLINGDESC` (Dwelling - Heating Cooling Description) | text · 2 / 2 / text · Central Heat / Central Heat | 76.78% / 76.78% | `has_central_air` | Derived only where a code identifies cooling | Do not infer from a missing value |
| Garage type | `BSMTGARAGE` (Dwelling - Integral Basement Garage (Number of Cars)) | numeric · 0 / 0 | 72.51% | `basement_garage` | Basement garage information only | Limited coverage |
| Garage capacity | `BSMTGARAGE` (Dwelling - Integral Basement Garage (Number of Cars)) | numeric · 0 / 0 | 72.51% | `basement_garage_spaces` | Basement garages only | No total capacity |
| Basement | `BASEMENT` (Dwelling - Basement) / `BASEMENTDESC` (Dwelling - Basement Description) | text · 5 / 2 / text · Full / Slab/Piers | 76.80% / 76.80% | `basement_type` | Show type or extent | Categorical |
| Fireplace | `FIREPLACES` (Dwelling - Number of Wood burning Fireplaces Stacks) | numeric · 0 / 0 | 69.68% | `fireplace_count` | Count if recorded | Potential predictor |
| Pool | Absent as a verified source field | — | — | `has_pool` | Requires another source | No verified assessment field |

## Property classification

| Desired feature | Availability and official fields | Type and example | Complete | Normalized name | Website use and source limitation | Valuation use |
| --- | --- | --- | --- | --- | --- | --- |
| Residential classification | `CLASS` (Class) / `CLASSDESC` (Class Description) | text · C / R / text · COMMERCIAL / RESIDENTIAL | 100.00% / 100.00% | `property_class` | R includes residential vacant land | Filter and stratify |
| Commercial classification | `CLASS` (Class) / `CLASSDESC` (Class Description) | text · C / R / text · COMMERCIAL / RESIDENTIAL | 100.00% / 100.00% | `property_class` | C marks commercial parcels | Exclude or model separately |
| Property use | `USECODE` (Land Use Code) / `USEDESC` (Land Use Code Description) | text · 404 / 20 / text · RETL/APT'S OVER / TWO FAMILY | 100.00% / 100.00% | `property_use` | Display apparent primary parcel use | Categorical |
| Land use | `USECODE` (Land Use Code) / `USEDESC` (Land Use Code Description) | text · 404 / 20 / text · RETL/APT'S OVER / TWO FAMILY | 100.00% / 100.00% | `land_use` | Detailed code label | Categorical with vintage |
| Occupancy | Absent as a verified source field | — | — | `occupancy_status` | Owner class is not occupancy | Needs separately corroborated data |
| Zoning | Absent as a verified source field | — | — | `zoning_district` | Use regulatory zoning source | External vintage required |
| Vacant land indicators | `USECODE` (Land Use Code) / `USEDESC` (Land Use Code Description) / `PROPERTYHOUSENUM` (Property Location House Number) | text · 404 / 20 / text · RETL/APT'S OVER / TWO FAMILY / text · 514 / 69 | 100.00% / 100.00% / 100.00% | `is_vacant_use` | Use verified codes and labels, zero house number is only a clue | Distinguish land-only from buildings |

## Financial characteristics

| Desired feature | Availability and official fields | Type and example | Complete | Normalized name | Website use and source limitation | Valuation use |
| --- | --- | --- | --- | --- | --- | --- |
| Assessed land value | `COUNTYLAND` (County Assessed Value for Land) | numeric · 53,000 / 114,700 | 100.00% | `county_assessed_land` | Label county assessed amount and tax year | Potential leakage |
| Assessed building value | `COUNTYBUILDING` (County Assessed Value for Building) | numeric · 81,700 / 139,300 | 100.00% | `county_assessed_building` | Label county assessed amount | Potential leakage |
| Total assessed value | `COUNTYTOTAL` (County Assessed Value Total) | numeric · 134,700 / 254,000 | 100.00% | `county_assessed_total` | Display assessed values with date and jurisdiction | Potential leakage and redundant components |
| Taxable value | `COUNTYTOTAL` (County Assessed Value Total) / `LOCALTOTAL` (Local Assessed Value Total) / `COUNTYEXEMPTBLDG` (County Exempt Building Amount) | numeric · 134,700 / 254,000 / numeric · 134,700 / 422,000 / numeric · 0 / 150,000 | 100.00% / 100.00% / 100.00% | `tax_assessment_basis` | County and local tax assessment can differ | Distinguish taxable assessment and bill |
| Market value fields | `FAIRMARKETLAND` (Fair Market Land Value) / `FAIRMARKETBUILDING` (Fair Market Building Value) / `FAIRMARKETTOTAL` (Fair Market Total Value) | numeric · 53,000 / 316,200 / numeric · 81,700 / 307,300 / numeric · 134,700 / 623,500 | 100.00% / 100.00% / 100.00% | `base_year_appraised_total` | Label county base-year appraisal | Not a current estimate |
| Last sale price | `SALEPRICE` (Sale Price) / `SALECODE` (Sale Validity Code) | numeric · 12129 / 1 / text · 2 / 3 | 98.60% / 98.90% | `last_recorded_sale_price` | Show source sale context | Exclude as predictor near target; verify codes |
| Last sale date | `SALEDATE` (Sale Date) / `RECORDDATE` (Record Date) | date · 10/26/2012 / 12/23/2011 / date · 10/26/2012 / 12/23/2011 | 99.03% / 69.64% | `last_recorded_sale_date` | Display sale and deed recording dates separately | Avoid later recorded information |
| Previous sale information | `PREVSALEDATE` (Previous Sale Date) / `PREVSALEPRICE` (Previous Sale Price) / `PREVSALEDATE2` (Previous Sale Date 2) / `PREVSALEPRICE2` (Previous Sale Price 2) | date · 11/14/1980 / 2/17/2004 / numeric · 12500 / 1 / date · 9/26/1984 / numeric · 76600 | 73.07% / 72.75% / 43.87% / 43.73% | `earlier_recorded_sales` | Limited prior sale slots | Prefer full transaction history |
| Tax exemption indicators | `TAXCODE` (Tax Status) / `TAXSUBCODE` (Tax Sub Code  (applies to PURTA only)) / `HOMESTEADFLAG` (Homestead Flag) / `FARMSTEADFLAG` (Farmstead Flag) / `CLEANGREEN` (Clean and Green Flag) / `ABATEMENTFLAG` (Abatement Flag) | text · E / T / text · — / text · HOM / text · — / text · Y / text · Y | 100.00% / 0.29% / 51.13% / 0.00% / 0.33% / 0.08% | `assessment_tax_exemptions` | Explain source flags and eligibility context | Prioritize privacy and omit flags from baseline |
