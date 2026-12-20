export const guides: Record<
  string,
  {
    title: string;
    summary: string;
    sections: [string, string][];
    source?: string;
    sourceLabel?: string;
  }
> = {
  "how-sheriff-sales-work": {
    title: "How sheriff sales work",
    summary:
      "Read an advertisement, follow the case, and check the official result.",
    sections: [
      [
        "Start with the dated report",
        "An advertisement identifies property associated with a sheriff sale proceeding. Check the printed auction date, docket, sale number and all reported parcels. One case can cover several parcels.",
      ],
      [
        "Follow changes",
        "Postponements, stays and withdrawals can change the course of a case. A past auction date alone cannot establish a completed sale. Review the latest notice and any published results.",
      ],
      [
        "Before participating",
        "Confirm the property, sale terms, requirements and current status directly with the Sheriff’s Office. Consult qualified advisers about title and other interests.",
      ],
    ],
    source: "https://sheriffalleghenycounty.com/real-estate-faq/",
    sourceLabel: "Sheriff’s Office real estate FAQ",
  },
  "data-sources": {
    title: "Data sources",
    summary:
      "Each property record combines dated county publications with verified parcel evidence.",
    sections: [
      [
        "Sheriff sale documents",
        "The ingestion pipeline preserves source revisions and publishes the selected report for each auction date and document type. Advertisement and result links appear separately when both exist.",
      ],
      [
        "County assessments and deeds",
        "A verified county parcel match connects a property to the currently observed assessment and dated ownership-transfer records. Missing or conflicting matches suppress parcel-specific details. Prices on shared deeds are withheld.",
      ],
      [
        "Locations",
        "WPRDC parcel centroids provide approximate positions within parcels. The local basemap uses Allegheny County municipal boundaries, major rivers and Census TIGER roads. Boundaries are generalized for browsing.",
      ],
    ],
    source:
      "https://data.wprdc.org/dataset/parcel-centroids-in-allegheny-county-with-geographic-identifiers",
    sourceLabel: "WPRDC parcel centroid releases",
  },
  "valuation-methodology": {
    title: "Valuation methodology",
    summary:
      "Market estimates require a validated model and a documented prediction interval.",
    sections: [
      [
        "Publication requirements",
        "A model publication must supply the estimate, lower and upper prediction bounds, nominal coverage, valuation date, model version, quality indicators and methodology. A separate pipeline must validate predictions on held-out properties.",
      ],
      [
        "What is available today",
        "The existing research examined relationships between historical sale prices and living area. Public records display an unavailable estimate until a validated model supplies a property-specific prediction.",
      ],
      [
        "Reading other values",
        "County assessed value, nominal deed consideration, the case cost and tax bid and an official auction result measure different things. Each appears under its own label. Estimates cannot guarantee a purchase price, return or bidding outcome.",
      ],
    ],
  },
  about: {
    title: "About this platform",
    summary:
      "An independent research index for Allegheny County, Pennsylvania.",
    sections: [
      [
        "Who it serves",
        "Residents, prospective buyers and researchers can browse public auction records, inspect changes over time and trace data back to a county source.",
      ],
      [
        "Independence",
        "This platform operates independently of the Allegheny County Sheriff’s Office. Refer questions about auction procedures and current availability to the office.",
      ],
    ],
  },
  disclaimer: {
    title: "Research disclaimer",
    summary: "County publications can change after an entry appears here.",
    sections: [
      [
        "Verify the source",
        "Check official notices, results and terms before making a financial decision. A listing may cover several parcels, and an address alone cannot confirm title or availability.",
      ],
      [
        "Financial information",
        "Assessments and historical prices do not establish a recommended bid. The platform provides informational research and does not provide legal, tax or investment advice.",
      ],
    ],
    source: "https://sheriffalleghenycounty.com/sheriffs-sales/",
    sourceLabel: "Official sheriff sale records",
  },
  privacy: {
    title: "Privacy",
    summary: "Property research without an account.",
    sections: [
      [
        "Saved properties",
        "Saving a property stores the card on your device using browser local storage. Remove a saved item with its bookmark button or clear site storage in your browser.",
      ],
      [
        "Requests",
        "Search terms and map bounds appear in shareable URLs and reach the web service. Infrastructure access logs may include requested URLs and IP addresses. Avoid entering personal information in search.",
      ],
      [
        "External resources",
        "The default map serves geographic assets from this site. If the operator enables an external basemap, its provider receives map requests. Official document links open the publisher’s website. The application includes no advertising network or analytics tracker by default.",
      ],
    ],
  },
};
