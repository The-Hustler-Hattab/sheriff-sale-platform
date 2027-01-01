export const paths = {
  start: "/guides/allegheny-county-sheriff-sale-beginners-guide",
  court: "/guides/how-to-search-allegheny-county-court-records",
  liens: "/guides/how-to-find-property-liens-allegheny-county",
  bid: "/guides/sheriff-sale-opening-bid-vs-mortgage-balance",
  types: "/guides/mortgage-foreclosure-vs-tax-lien-sales",
  checklist: "/guides/sheriff-sale-due-diligence-checklist",
};
export const resources = {
  countyClass: [
    "Pennsylvania Superior Court",
    "See page 4, note 3 for Allegheny County’s second-class designation.",
    "https://www.pacourts.us/assets/opinions/Superior/out/J-A26029-24m%20-%20106241761294925795.pdf?cb=1#page=4",
  ],
  sales: [
    "Sheriff’s sales",
    "Find the latest sale list, court updates and results.",
    "https://sheriffalleghenycounty.com/sheriffs-sales/",
  ],
  registration: [
    "Virtual sale registration",
    "Check the registration window, bidder form and livestream.",
    "https://sheriffalleghenycounty.com/virtual-sheriffs-sale/",
  ],
  bidders: [
    "Bidder information",
    "Review deposits, payment deadlines and purchaser responsibilities.",
    "https://sheriffalleghenycounty.com/bidders/",
  ],
  faq: [
    "Sheriff’s real estate FAQ",
    "Check how bidding works and what can stop a sale.",
    "https://sheriffalleghenycounty.com/real-estate-faq/",
  ],
  court: [
    "Department of Court Records",
    "Search civil cases by docket number or block and lot.",
    "https://dcr.alleghenycounty.us/",
  ],
  property: [
    "County Real Estate Portal",
    "Match a parcel to its assessment, taxing districts and property details.",
    "https://realestate.alleghenycounty.us/",
  ],
  deeds: [
    "County land records",
    "Locate recorded deeds, mortgages and mortgage satisfactions.",
    "https://www.alleghenycounty.us/Government/Records/Land-Records",
  ],
  taxes: [
    "Allegheny County Treasurer",
    "Check county taxes and request a tax certification.",
    "https://www.alleghenycountytreasurer.us/Real-Estate-Taxes",
  ],
  local: [
    "Municipal and school taxes",
    "Find local and school millage rates. Contact each collector separately for balances.",
    "https://www.alleghenycountytreasurer.us/Real-Estate-Taxes/Millage-Rates",
  ],
  flood: [
    "FEMA Flood Map Service Center",
    "Look up mapped flood hazards by address.",
    "https://msc.fema.gov/portal/home",
  ],
  foreclosure: [
    "Pennsylvania mortgage foreclosure rules",
    "Read Rules 1141–1150, including what a complaint must identify.",
    "https://www.pacodeandbulletin.gov/secure/pacode/data/231/chapter1000/subchapItoc.html",
  ],
  rules: [
    "Pennsylvania execution rules",
    "Check Title 231, Chapter 3000 for writs, notice, sale and deed procedure.",
    "https://www.pacodeandbulletin.gov/secure/pacode/data/231/chapter3000/chap3000toc.html",
  ],
  lienLaw: [
    "Municipal Claim and Tax Lien Law",
    "Check claim procedures, sale provisions and redemption in Act 153 of 1923.",
    "https://www.legis.state.pa.us/WU01/LI/LI/US/HTM/1923/0/0153..HTM",
  ],
  redemption: [
    "Section 32 of Act 153",
    "Read the timing, vacancy test and conditions for redemption.",
    "https://www.legis.state.pa.us/WU01/LI/LI/US/HTM/1923/0/0153.000.000.032.000..HTM",
  ],
  location: [
    "Civil real estate cover sheet",
    "See the county’s location certification, block/lot and tiebreaker fields.",
    "https://www.alleghenycounty.us/files/assets/county/v/1/government/records/documents/real-estate-cover.pdf",
  ],
} as const;
export type Resource = keyof typeof resources;
export interface GuideMeta {
  title: string;
  slug: string;
  description: string;
  author: string;
  published: string;
  updated: string;
  category: string;
  tags: string[];
  image: string;
  alt: string;
  minutes: number;
  seoTitle: string;
  seoDescription: string;
  related: string[];
  featured: boolean;
  draft: boolean;
  references: Resource[];
  order: number;
}
export const blockTypes = [
  "text",
  "info",
  "warning",
  "experience",
  "faq",
  "image",
  "calculator",
  "checklist",
  "chart",
  "glossary",
  "steps",
  "table",
] as const;
export interface ArticleBlock {
  rows?: [string, number][];
  kind: (typeof blockTypes)[number];
  title: string;
  html: string;
}
export interface GuideArticle extends GuideMeta {
  toc: { id: string; label: string }[];
  blocks: ArticleBlock[];
}
export const illustrations = {
  "sheriff-advertisement": [
    1540,
    370,
    "Sheriff advertisement for MG-23-000226. Mortgage foreclosure, stayed, $8,130.01 Cost and Tax Bid, parcel 18-J-112.",
    "1 Case number · 2 Sale type · 3 Status · 4 Cost and Tax Bid · 5 Parcel/Tax ID. Enlargements below the notice show the two search keys.",
  ],
  "court-case-search": [
    1120,
    420,
    "Case number search with MG-23-000226 entered in the single Non Standard Case ID box.",
    "1 Select Search By Case Number. 2 Enter the complete ID. 3 Choose Search.",
  ],
  "court-case-details": [
    1740,
    354,
    "Case details show $64,363.89 in dispute and a current status of Settled and Discontinued.",
    "4 Amount in Dispute · 5 Current Status. The Docket Report link sits above the case details.",
  ],
  "parcel-fields": [
    1090,
    174,
    "Block 18, letter J and lot 112 in three boxes with Search to the right.",
    "1 Block · 2 Letter · 3 Lot · 4 Search. The gray tiebreaker examples are not part of this parcel ID.",
  ],
  "parcel-dockets": [
    1020,
    640,
    "Seven docket links for 18J112 include four tax lien satisfactions, two discontinued foreclosures and one municipal lien.",
    "5 Read Case Type. 6 Check Last Docket Filing. 7 Open each relevant Case ID.",
  ],
  "municipal-lien-filing": [
    1420,
    256,
    "Municipal lien GD-21-012006 lists Certificate of Location in Pittsburgh ward 28.",
    "Enlarged row. Follow the case link (7) to investigate the filing (6).",
  ],
} as const;
