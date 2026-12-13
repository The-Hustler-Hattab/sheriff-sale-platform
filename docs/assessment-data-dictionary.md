# Assessment data dictionary

Verified December 12, 2026 against all 584,996 rows of the November 30 export. All 86 observed source fields appear below. Definitions and examples originate in the official field dictionary. Complete means nonblank after whitespace checks. Identifiers and categories stay text even when they look numeric. [WPRDC field dictionary](https://data.wprdc.org/dataset/property-assessments/resource/c665470c-ee72-4f0d-b772-4f09c2145f2a)

The local generated column CSV and JSON include complete definitions, exact counts, distinct values, blank and null percentages, ranges, invalid values, top frequencies, and exact numeric quantiles. Mailing and legal text can contain individual data. The examples below use the publisher’s examples while omitting notice and legal text examples.

## Identity and geography

| Source name | County label and definition overview | Inferred type | Complete | Distinct | Publisher example |
| --- | --- | --- | ---: | ---: | --- |
| `PARID` | Parcel Identification Number · A 16 character unique identifier for the parcel. | text | 100.00% | 584,996 | 0023S00162000000 / 1468J00244000000 |
| `PROPERTYHOUSENUM` | Property Location House Number · House Number for the physical location of property; may be zero or blank. | text | 100.00% | 10,949 | 514 / 69 |
| `PROPERTYFRACTION` | Property Location House Number Fraction · Continued House Number information for the physical location of property; such as 1/2, the house number ending range, or a letter. | text | 2.28% | 3,852 | -73 |
| `PROPERTYADDRESS` | Property Location Street Name · Street name for the physical location of the property, including directional indicators and suffixes. | text | 99.98% | 16,145 | E OHIO ST / STROUSS RD |
| `PROPERTYCITY` | Property Location City Name · City where the property is physically located. | text | 100.00% | 105 | PITTSBURGH / IMPERIAL |
| `PROPERTYSTATE` | Property Location State Name · State where the property is physically located. | text | 100.00% | 1 | PA / PA |
| `PROPERTYUNIT` | Property Location Unit Number · Unit numbers for the property, such as condo units (e.g. 1, 3C, 115A, B13, etc….). | text | 1.63% | 2,036 | — |
| `PROPERTYZIP` | Property Location Zip code, first 5 digits · Zip Code where the property is physically located. | text | 100.00% | 126 | 15212 / 15126 |
| `MUNICODE` | Municipality Code (Tax District) · Municipality number associated with specified parcel. | text | 100.00% | 175 | 123 / 910 |
| `MUNIDESC` | Municipality Name · Municipality name associated with specified parcel. | text | 100.00% | 175 | 23rd Ward - PITTSBURGH / Findlay |
| `SCHOOLCODE` | School District Code · School district number associated with specified parcel. | text | 100.00% | 46 | 47 / 43 |
| `SCHOOLDESC` | School District Name · School district name associated with specified parcel. | text | 100.00% | 46 | City Of Pittsburgh / West Allegheny |
| `LEGAL1` | Legal Description 1 · Line 1 of parcel legal description from the Deed. | text | 100.00% | 515,900 | Examples omitted for this field |
| `LEGAL2` | Legal Description 2 · Line 2 continuation of parcel legal description from the Deed. | text | 89.10% | 370,045 | Examples omitted for this field |
| `LEGAL3` | Legal Description 3 · Line 3 continuation of parcel legal description from the Deed. | text | 57.46% | 241,403 | Examples omitted for this field |
| `NEIGHCODE` | Neighborhood Number · The ID number for the valuation neighborhood containing this parcel. Valuation neighborhoods were delineated as part of the 2013… | text | 100.00% | 998 | 51C51 / 91004 |
| `NEIGHDESC` | Neighborhood Name · The name associated with the valuation neighborhood number, if a name exists. | text | 99.84% | 561 | PITTSBURGH URBAN / 91004 |
| `ALT_ID` | Alternate Parcel Identification Number · In tax year 2007, parcel ID numbers within certain municipalities were converted to conform to Allegheny County's standard naming… | text | 4.46% | 25,974 | 9910X00529000000 |

## Classification and provenance

| Source name | County label and definition overview | Inferred type | Complete | Distinct | Publisher example |
| --- | --- | --- | ---: | ---: | --- |
| `OWNERCODE` | Owner Type Code 1 · Numeric code categorizes owner as individuals ('REGULAR' ) vs corporations ('CORPORATION'). | text | 100.00% | 10 | 20 / 11 |
| `OWNERDESC` | Owner Description · Descriptions for numeric owner codes. [e.g. individuals ('REGULAR' ) vs corporations ('CORPORATION')] | text | 100.00% | 10 | CORPORATION / REGULAR-ETAL |
| `CLASS` | Class · Broad self-explanatory categories for describing the general use of a parcel. Categories: R - RESIDENTIAL, U - UTILITIES, I - INDUSTRIAL, C… | text | 100.00% | 7 | C / R |
| `CLASSDESC` | Class Description · Broad self-explanatory categories for describing the general use of a parcel. Categories: R - RESIDENTIAL, U - UTILITIES, I - INDUSTRIAL, C… | text | 100.00% | 7 | COMMERCIAL / RESIDENTIAL |
| `USECODE` | Land Use Code · More detailed than class, these categories further describe the primary use of the parcel. There are about 200 self-explanatory categories. | text | 100.00% | 159 | 404 / 20 |
| `USEDESC` | Land Use Code Description · More detailed than class, these categories further describe the primary use of the parcel. There are about 200 self-explanatory categories. | text | 100.00% | 158 | RETL/APT'S OVER / TWO FAMILY |
| `RECORDDATE` | Record Date · Date the sale was recorded in the Department of Real Estate (mm/dd/yyyy). | date | 69.64% | 7,433 | 10/26/2012 / 12/23/2011 |
| `CARDNUMBER` | Dwelling - Building (card) Number · For parcels having more than one building only one building is shown. This field contains the number of the building being shown (which is… | text | 76.82% | 15 | 2 / 1 |
| `ASOFDATE` | The run date of this file · The run date of this file. | date | 100.00% | 1 | 18-Jun-15 / 19-Jun-15 |

## Land, building and exemptions

| Source name | County label and definition overview | Inferred type | Complete | Distinct | Publisher example |
| --- | --- | --- | ---: | ---: | --- |
| `LOTAREA` | Sum of Area of Land · Total square footage of land. | numeric | 100.00% | 55,639 | 1621 / 9215797 |
| `HOMESTEADFLAG` | Homestead Flag · A property owner may apply for a homestead reduction on their primary residence. If granted (indicated by 'HOM') the owner will receive a… | text | 51.13% | 1 | HOM |
| `FARMSTEADFLAG` | Farmstead Flag · A property owner may apply for a farmstead reduction if their primary residence is a farm with at least 10 contiguous acres. If granted… | text | 0.00% | 1 | — |
| `CLEANGREEN` | Clean and Green Flag · This field indicates that a parcel is receiving a reduction in their assessment due to the state’s Clean and Green preferential assessment… | text | 0.33% | 1 | Y |
| `ABATEMENTFLAG` | Abatement Flag · This field indicates that a parcel is receiving a reduction in their County assessment due to a County-approved incentive program. Specific… | text | 0.08% | 1 | Y |
| `STYLE` | Dwelling - Architectural Style · The building style. | text | 76.81% | 29 | 9 / M1 |
| `STYLEDESC` | Dwelling - Architectural Style Description · Description for building style. | text | 76.81% | 28 | TOWNHOUSE / MANUFACTURED |
| `STORIES` | Dwelling - Number of Stories · Refers to the story height of the main dwelling. Attics are not included. A fractional story height (e.g. 1.5) denotes an upper story where… | numeric | 76.81% | 11 | 2 / 1 |
| `YEARBLT` | Dwelling - Year Built · The original date of construction. | numeric | 76.82% | 232 | 1980 / 1979 |
| `EXTERIORFINISH` | Dwelling - Exterior Wall code · The exterior wall type. | text | 76.81% | 8 | 1 / 1 |
| `EXTFINISH_DESC` | Dwelling - Exterior Wall Description · Description of building material used for exterior walls. | text | 76.81% | 8 | Frame / Frame |
| `ROOF` | Dwelling - Roof · The roofing material type. | text | 76.68% | 6 | 1 / 3 |
| `ROOFDESC` | Dwelling - Roof Description · Description of roofing material. | text | 76.68% | 6 | SHINGLE / METAL |
| `BASEMENT` | Dwelling - Basement · This code describes the basement under the main part of the dwelling, and categorizes its size in relation to the main dwelling. 1. NONE -… | text | 76.80% | 5 | 5 / 2 |
| `BASEMENTDESC` | Dwelling - Basement Description · Description of basement type, if one exists. | text | 76.80% | 5 | Full / Slab/Piers |
| `GRADE` | Dwelling - Grade · Grade refers to quality of construction: A, X, XX - have superior materials and workmanship and are typically custom designed or historic… | text | 76.81% | 21 | C / D+ |
| `GRADEDESC` | Dwelling - Grade Description · Grade refers to quality of construction: A, X, XX - Very Good and Excellent - have superior materials and workmanship and are typically… | text | 76.81% | 21 | AVERAGE / BELOW AVERAGE + |
| `CONDITION` | Dwelling - Condition · Code for the overall physical condition or state of repair of a structure, relative to its age. Indicated by number and description: 1-… | text | 76.80% | 8 | 3 / 5 |
| `CONDITIONDESC` | Dwelling - Condition Description · Description for the overall physical condition or state of repair of a structure, relative to its age. Indicated by number and description:… | text | 76.80% | 8 | AVERAGE / POOR |
| `CDU` | Dwelling - CDU · CDU is a composite rating for structures measuring: Condition (physical condition relative to age), Desirability (location, style), and… | text | 76.80% | 8 | AV / PR |
| `CDUDESC` | Dwelling - CDU Description · CDU is a composite rating for structures measuring: Condition (physical condition relative to age), Desirability (location, style), and… | text | 76.80% | 8 | AVERAGE / POOR |
| `TOTALROOMS` | Dwelling - Total Rooms · Total number of rooms in the main dwelling. This includes Rec-rooms and FBLA (Finished Basement Living Area). This count is for descriptive… | numeric | 76.80% | 39 | 7 / 4 |
| `BEDROOMS` | Dwelling - Bedrooms · The total number of separate rooms designed to be used as bedrooms. If a room was designed to be a bedroom, but is being utilized for some… | numeric | 76.81% | 18 | 3 / 2 |
| `FULLBATHS` | Dwelling - Full Baths · A full bath has a toilet, sink and bathing facility (shower or tub). | numeric | 76.80% | 13 | 1 / 1 |
| `HALFBATHS` | Dwelling - Half Baths · A half bath has a toilet and sink only. | numeric | 76.00% | 11 | 0 / 0 |
| `HEATINGCOOLING` | Dwelling - Heating Cooling · Code for the type of Heating / Cooling system. | text | 76.78% | 16 | 2 / 2 |
| `HEATINGCOOLINGDESC` | Dwelling - Heating Cooling Description · Description for the type Heating / Cooling system. | text | 76.78% | 15 | Central Heat / Central Heat |
| `FIREPLACES` | Dwelling - Number of Wood burning Fireplaces Stacks · The number of wood-burning fireplace chimneys/vents. This need not equal the number of working fireplaces in the dwelling. This number… | numeric | 69.68% | 12 | 0 / 0 |
| `BSMTGARAGE` | Dwelling - Integral Basement Garage (Number of Cars) · The number of vehicle spaces available in a garage that is basement level and comprises a portion of the main dwelling’s basement. This… | numeric | 72.51% | 7 | 0 / 0 |
| `FINISHEDLIVINGAREA` | Dwelling - Total Square Feet of Living Area · Finished living area, as measured from the outside of the structure. | numeric | 76.82% | 6,445 | 766 / 660 |

## Financial and transactions

| Source name | County label and definition overview | Inferred type | Complete | Distinct | Publisher example |
| --- | --- | --- | ---: | ---: | --- |
| `TAXCODE` | Tax Status · Tax Status indicates whether or not real estate taxes apply to a parcel's assessment. Parcels may be Taxable (must pay local taxes), Exempt… | text | 100.00% | 3 | E / T |
| `TAXDESC` | Tax Status Description · Description for Tax Status codes: '10 - Exempt', '20 - Taxable' or '12 - Public Utility Realty Tax - PURTA'. | text | 100.00% | 3 | 10 - Exempt / 20 - Taxable |
| `TAXSUBCODE` | Tax Sub Code  (applies to PURTA only) · Tax Sub Code applies only to parcels having the PURTA tax status. Public Utilities may not have to pay taxes (E-Exempt) or they may have to… | text | 0.29% | 2 | — |
| `TAXSUBCODE_DESC` | Tax Sub Code Description · Values: E - 'PURTA - Exempt', T - 'PURTA -Taxable' or null. | text | 0.29% | 2 | — |
| `SALEDATE` | Sale Date · Date the sale occurred (mm/dd/yyyy). | date | 99.03% | 27,901 | 10/26/2012 / 12/23/2011 |
| `SALEPRICE` | Sale Price · Amount paid for the sale (also called the consideration). | numeric | 98.60% | 36,188 | 12129 / 1 |
| `SALECODE` | Sale Validity Code · A subjective categorization (code) as to whether or not the sale price was representative of current market value. These categorizations… | text | 98.90% | 76 | 2 / 3 |
| `SALEDESC` | Sale Validity Code Description · A subjective categorization (description) as to whether or not the sale price was representative of current market value. These… | text | 98.71% | 27 | CITY TREASURER / LOVE&AFFECTION |
| `DEEDBOOK` | Book Number · Cross-reference to the physical book number where the deed is on file in the Department of Real Estate. | text | 93.47% | 20,444 | TR13 / 14772 |
| `DEEDPAGE` | Page Number · Page within the specified deed book corresponding to the first page of this physical deed. | text | 93.43% | 2,346 | 475 / 341 |
| `PREVSALEDATE` | Previous Sale Date · Date the previous sale occurred (mm/dd/yyyy). | date | 73.07% | 23,953 | 11/14/1980 / 2/17/2004 |
| `PREVSALEPRICE` | Previous Sale Price · Amount paid for the previous sale. | numeric | 72.75% | 26,295 | 12500 / 1 |
| `PREVSALEDATE2` | Previous Sale Date 2 · Date the 2nd previous sale occurred (mm/dd/yyyy). | date | 43.87% | 21,604 | 9/26/1984 |
| `PREVSALEPRICE2` | Previous Sale Price 2 · Amount paid for the 2nd previous sale. | numeric | 43.73% | 18,459 | 76600 |
| `CHANGENOTICEADDRESS1` | Change Notice Full Address 1 · Address of owner of the property. | text | 97.94% | 400,670 | Examples omitted for this field |
| `CHANGENOTICEADDRESS2` | Change Notice Full Address 2 · Address of owner of the property. | text | 2.94% | 1,240 | Examples omitted for this field |
| `CHANGENOTICEADDRESS3` | Change Notice Full Address 3 · Address of owner of the property. | text | 97.96% | 4,359 | Examples omitted for this field |
| `CHANGENOTICEADDRESS4` | Change Notice Full Address 4 · Address of owner of the property. | text | 97.94% | 6,283 | Examples omitted for this field |
| `COUNTYBUILDING` | County Assessed Value for Building · The assessed property value of the building for county tax purposes. This amount reflects the remaining assessment after any preferential… | numeric | 100.00% | 14,579 | 81,700 / 139,300 |
| `COUNTYLAND` | County Assessed Value for Land · The assessed property value of the land for county tax purposes. This amount reflects the remaining assessment after any preferential… | numeric | 100.00% | 7,906 | 53,000 / 114,700 |
| `COUNTYTOTAL` | County Assessed Value Total · The assessed property value (land and building together) for county tax purposes. This amount reflects the remaining assessment after any… | numeric | 100.00% | 15,768 | 134,700 / 254,000 |
| `COUNTYEXEMPTBLDG` | County Exempt Building Amount · The amount of assessment reduction granted on a building by the County (for county taxes only) under incentive programs for new… | numeric | 100.00% | 492 | 0 / 150,000 |
| `LOCALBUILDING` | Local  Assessed Value for Building · The assessed property value of the building for local tax purposes (for schools and municipalities). This amount reflects the remaining… | numeric | 100.00% | 14,634 | 81,700 / 307,300 |
| `LOCALLAND` | Local Assessed Value for Land · The assessed property value of the land for local tax purposes (for schools and municipalities). This amount reflects the remaining… | numeric | 100.00% | 7,909 | 53,000 / 114,700 |
| `LOCALTOTAL` | Local Assessed Value Total · The assessed property value (land and building together) for local tax purposes (for schools and municipalities). This amount reflects the… | numeric | 100.00% | 15,781 | 134,700 / 422,000 |
| `FAIRMARKETBUILDING` | Fair Market Building Value · The base year appraised fair market value of the building. This value has had no reductions, not even Clean and Green preferential… | numeric | 100.00% | 14,455 | 81,700 / 307,300 |
| `FAIRMARKETLAND` | Fair Market Land Value · The base year appraised fair market value of the land. This value has had no reductions, not even Clean and Green preferential assessment… | numeric | 100.00% | 7,774 | 53,000 / 316,200 |
| `FAIRMARKETTOTAL` | Fair Market Total Value · The base year appraised fair market value of land and building together. This value has had no reductions, not even Clean and Green… | numeric | 100.00% | 15,675 | 134,700 / 623,500 |
| `TAXYEAR` | The current certified tax year · The applicable year for which real estate taxes would apply for the parcel. Allegheny County currently assesses value based on how the… | numeric | 100.00% | 1 | 2015 / 2015 |
