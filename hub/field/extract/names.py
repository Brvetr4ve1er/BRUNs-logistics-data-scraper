"""Field names and other fixed lists, kept free of Django.

A test checks that READS matches field.fields.FIELDS.
"""
READS = {
    "PASSPORT": ("surname", "given_names", "document_number", "nationality", "dob", "sex", "expiry_date",
                 "place_of_birth", "issue_date", "national_number"),
    "ID_CARD": ("surname", "given_names", "document_number", "dob", "surname_ar", "given_names_ar",
                "national_number", "sex", "place_of_birth", "issue_date", "expiry_date"),
    "BIRTH_CERTIFICATE": ("surname", "given_names", "dob", "certificate_number", "surname_ar", "given_names_ar",
                          "place_of_birth", "father_name", "mother_name", "registration_year", "commune",
                          "national_number"),
    "FAMILY_BOOK": ("husband_name", "wife_name", "marriage_date", "booklet_number"),
    "MARRIAGE_CERTIFICATE": ("husband_name", "wife_name", "marriage_date", "marriage_place", "certificate_number"),
    # Kept as pictures only.
    "PROOF_OF_ADDRESS": (), "BANK_STATEMENT": (), "OTHER": (),
}

# ISO 3166-1 alpha-3, then the extra codes of ICAO Doc 9303 part 3.
COUNTRIES = frozenset("""
ABW AFG AGO AIA ALA ALB AND ARE ARG ARM ASM ATA ATF ATG AUS AUT AZE BDI BEL BEN BES BFA BGD BGR BHR BHS BIH BLM BLR
BLZ BMU BOL BRA BRB BRN BTN BVT BWA CAF CAN CCK CHE CHL CHN CIV CMR COD COG COK COL COM CPV CRI CUB CUW CXR CYM CYP
CZE DEU DJI DMA DNK DOM DZA ECU EGY ERI ESH ESP EST ETH FIN FJI FLK FRA FRO FSM GAB GBR GEO GGY GHA GIB GIN GLP GMB
GNB GNQ GRC GRD GRL GTM GUF GUM GUY HKG HMD HND HRV HTI HUN IDN IMN IND IOT IRL IRN IRQ ISL ISR ITA JAM JEY JOR JPN
KAZ KEN KGZ KHM KIR KNA KOR KWT LAO LBN LBR LBY LCA LIE LKA LSO LTU LUX LVA MAC MAF MAR MCO MDA MDG MDV MEX MHL MKD
MLI MLT MMR MNE MNG MNP MOZ MRT MSR MTQ MUS MWI MYS MYT NAM NCL NER NFK NGA NIC NIU NLD NOR NPL NRU NZL OMN PAK PAN
PCN PER PHL PLW PNG POL PRI PRK PRT PRY PSE PYF QAT REU ROU RUS RWA SAU SDN SEN SGP SGS SHN SJM SLB SLE SLV SMR SOM
SPM SRB SSD STP SUR SVK SVN SWE SWZ SXM SYC SYR TCA TCD TGO THA TJK TKL TKM TLS TON TTO TUN TUR TUV TWN TZA UGA UKR
UMI URY USA UZB VAT VCT VEN VGB VIR VNM VUT WLF WSM YEM ZAF ZMB ZWE
D GBD GBN GBO GBP GBS EUE RKS UNO UNA UNK XXA XXB XXC XXX XOM XPO XCO XEC XBA XIM XCC XCE XES XMP XDC UTO
""".split())

# The nationality words we can turn into a code. Any other word is left to the reviewer.
NATIONALITIES = {
    "ALGERIENNE": "DZA", "ALGERIEN": "DZA", "ALGERIAN": "DZA", "TUNISIENNE": "TUN", "TUNISIEN": "TUN",
    "TUNISIAN": "TUN", "MAROCAINE": "MAR", "MAROCAIN": "MAR", "MOROCCAN": "MAR", "LIBYENNE": "LBY",
    "LIBYEN": "LBY", "LIBYAN": "LBY", "FRANCAISE": "FRA", "FRANCAIS": "FRA", "FRENCH": "FRA", "UTOPIAN": "UTO",
}
