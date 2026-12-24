"""Invented names. Every domain is under .example, which can never be registered."""

from larkmoor.world.model import Territory

FIRST = (
    "Ingrid Tobias Maren Henrik Solveig Anders Liv Jonas Klara Felix Greta Lukas Hanna Moritz Edith Rupert Imogen "
    "Callum Nora Declan Beatrix Miles Harriet Owen Naomi Caleb Priya Mateo Amara Silas June Emmett Teresa Wen Farah "
    "Luca Odile Bram Saskia Viktor Yara Dmitri Elif Rowan Selma"
).split()
LAST = (
    "Solheim Bakkerud Lindqvist Ekelund Haugland Vestby Brandt Kessler Vogt Amsel Reuter Dietz Ashdown Pemberton "
    "Garrity Loxley Thwaite Marlowe Okafor Delgado Whitlock Pruitt Hargrove Nakata Sandoval Iyer Castellan Moreau "
    "Verhoeven Dekker Osei Tremblay Novak Halloran Stroud Winslow Fenwick Abara Lindgren Sorley Quist Tamm Berglund "
    "Rainer Oakes"
).split()

STEMS = {
    Territory.NORDICS: (
        "Nordlys Fjellheim Havbris Skogvik Kystvern Bjelland Sundvall Isdal Lyngmark Storvika Torsund Eldhavn Myrland "
        "Grenvik Aurvang Solbakk"
    ).split(),
    Territory.DACH: (
        "Falkenried Rheinwart Morgenthal Lindauer Steinhagen Waldburger Kronfeld Eschweg Talheimer Birkenau-West "
        "Hohenruck Silberbach Ottergau Marschall Nebelhorn Winterfeld"
    ).split(),
    Territory.UKI: (
        "Aldermere Brightmoor Caldwick Penhallow Wexcombe Dunmarrow Harrowgate Larchfield Stonebeck Kilbrannan Ashgrove "
        "Merrivale Coldstream Fairholt Greywell Oakhampton"
    ).split(),
    Territory.NORTH_AMERICA: (
        "Cedarline Harborlight Bluemesa Prairiewood Juniper Stillwater Northgate Copperfield Redwillow Summitview "
        "Lakemont Ironbridge Silverpine Eastvale Mapleton Clearbrook"
    ).split(),
}
# A real matcher must keep these apart from the customer whose name they resemble.
LOOKALIKES = {
    Territory.NORDICS: ("Fjellheim", "Fjellhaug"),
    Territory.DACH: ("Falkenried", "Falkenroth"),
    Territory.UKI: ("Aldermere", "Aldermoor"),
    Territory.NORTH_AMERICA: ("Cedarline", "Cedarlane"),
}
# (short form, legal form); the last one of each list marks a sister company of another customer.
FORMS = {
    Territory.NORDICS: (
        ("Forsikring", "Forsikring AS"),
        ("Försäkring", "Försäkring AB"),
        ("Liv", "Livsforsikring AS"),
    ),
    Territory.DACH: (
        ("Versicherung", "Versicherung AG"),
        ("Sach", "Sachversicherung AG"),
        ("Leben", "Lebensversicherung AG"),
    ),
    Territory.UKI: (
        ("Mutual", "Mutual Insurance plc"),
        ("Insurance", "Insurance plc"),
        ("Life", "Life Assurance Ltd"),
    ),
    Territory.NORTH_AMERICA: (
        ("Mutual", "Mutual Insurance Company"),
        ("Casualty", "Casualty Inc."),
        ("Life", "Life Insurance Company"),
    ),
}
COUNTRIES = {
    Territory.NORDICS: ("Norway", "Sweden", "Denmark"),
    Territory.DACH: ("Germany", "Austria", "Switzerland"),
    Territory.UKI: ("United Kingdom", "Ireland"),
    Territory.NORTH_AMERICA: ("United States", "Canada"),
}
CURRENCY = {
    Territory.NORDICS: "EUR", Territory.DACH: "EUR", Territory.UKI: "GBP", Territory.NORTH_AMERICA: "USD",
}  # fmt: skip
CONTACT_TITLES = (
    "Head of Operations",
    "Chief Information Officer",
    "Claims Director",
    "Finance Manager",
    "IT Service Owner",
)

PRODUCTS = {
    "POL": "Larkmoor Policy",
    "BIL": "Larkmoor Billing",
    "CLM": "Larkmoor Claims",
    "PRT": "Larkmoor Portal",
    "ANL": "Larkmoor Analytics",
}

FEATURES = {
    "POL": (
        "mid-term adjustments for fleet policies", "electronic signature of policy documents", "usage-based motor rating",
        "bulk import of group policies", "reinsurance treaty register", "automatic lapse letters",
    ),
    "BIL": (
        "SEPA instant payments", "multi-currency premium ledger", "instalment plans with card payments",
        "direct debit mandates by e-mail", "commission statements for brokers", "write-off approval workflow",
    ),
    "CLM": (
        "first notice of loss by photo", "supplier invoices by e-invoice", "fraud score on new claims",
        "reserve history export", "catastrophe event codes", "recovery tracking for subrogation",
    ),
    "PRT": (
        "single sign-on for brokers", "document upload from a phone", "quote comparison page",
        "accessibility level AA for the customer portal", "delegated user administration",
    ),
    "ANL": (
        "IFRS 17 cohort report", "bordereaux export in CSV", "daily loss ratio dashboard",
        "data share to a customer's own lake", "report subscriptions by e-mail",
    ),
}  # fmt: skip
DEFECTS = {
    "POL": (
        "Renewal batch stops at policies with two insured persons", "Endorsement date jumps to the first of the month",
        "Policy search times out above 200,000 policies", "Premium rounding differs between offer and policy",
        "Cancelled policies appear in the renewal list", "Address change is lost when two users save",
    ),
    "BIL": (
        "Invoice total differs from the ledger by one cent", "Direct debit file is rejected for long names",
        "Dunning letters go out for paid invoices", "Credit notes ignore the premium tax", "Bank import hangs on empty lines",
    ),
    "CLM": (
        "Claim photos over 10 MB time out", "Reserve update is posted twice", "Payment to a supplier stays in draft",
        "Claim list is empty for users with two roles", "Letter to the claimant uses the wrong template",
    ),
    "PRT": (
        "Password reset link expires at once", "Portal shows another language after sign-in",
        "Uploaded documents are missing in the policy", "Quote page fails for postcodes with a leading zero",
    ),
    "ANL": (
        "Monthly report misses the last day", "Loss ratio counts reopened claims twice", "Export stops after 100,000 rows",
        "Dashboard shows yesterday's figures until noon",
    ),
}  # fmt: skip
SECURITY_DEFECTS = {
    "PRT": "Session cookie survives sign-out in the portal",
    "POL": "Document link can be opened without signing in",
}
