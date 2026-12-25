"""Exchange-confirmed changes only. Keep the database's stable listing ID."""
BOSCH = {"NSE": "BOSCHLTD", "BSE": "500530"}
OLD = "INE323A01026"
NEW = "INE323A01034"
EX = "2026-12-23"
NOTICE = "https://nsearchives.nseindia.com/content/circulars/CML78084.pdf"
BSE_NOTICE = "https://www.bseindia.com/downloads/UploadDocs/Notices/20261217-57/20261217-57.pdf"


def as_of(exchange, key, isin, day):
    if day and BOSCH.get(exchange) == key and isin in (OLD, NEW):
        return NEW if str(day) >= EX else OLD
    return isin
