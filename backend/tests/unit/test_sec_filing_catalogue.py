from datetime import date

import pytest

from app.services.business_quality.sec_filings import (
    SECFilingCatalogueService,
    _date,
    parse_submission_rows,
)


def payload():
    return {"filings": {"recent": {
        "accessionNumber": ["0000789019-23-000010", "0000789019-24-000020", "0000789019-24-000030"],
        "filingDate": ["2023-07-27", "2024-02-02", "2024-04-25"],
        "reportDate": ["2023-07-01", "2023-12-31", "2024-03-31"],
        "acceptanceDateTime": ["20230727160000", "20240202160000", "20240425160000"],
        "form": ["10-K", "10-K", "10-Q"],
        "primaryDocument": ["a.htm", "b.htm", "c.htm"],
    }, "files": []}}


def test_sec_submission_dates_require_date_only_lexical_form():
    assert _date("2024-01-31") == date(2024, 1, 31)
    for value in (
        "20240131",
        "2024-W05-3",
        "2024-1-31",
        "2024-01-31T00:00:00",
        20240131,
        None,
    ):
        assert _date(value) is None


def test_parse_sec_filings_and_construct_archive_urls():
    rows = parse_submission_rows(payload(), cik="789019")
    assert len(rows) == 3
    assert rows[0].cik == "0000789019"
    assert rows[0].filing_date == date(2023, 7, 27)
    assert rows[0].primary_document_url.endswith("/a.htm")
    assert len(rows[0].record_hash) == 64


def test_invalid_filing_date_rows_are_skipped():
    data = payload()
    data["filings"]["recent"]["filingDate"][0] = "20230727"
    data["filings"]["recent"]["filingDate"][1] = 20240202
    rows = parse_submission_rows(data, cik="789019")
    assert len(rows) == 1
    assert rows[0].accession_number.endswith("000030")


def test_filter_by_filing_date_and_form():
    rows = parse_submission_rows(payload(), cik="789019", forms=("10-K",),
                                 filed_from=date(2024, 1, 1))
    assert len(rows) == 1 and rows[0].accession_number.endswith("000020")


def test_inconsistent_sec_arrays_rejected():
    data = payload()
    data["filings"]["recent"]["form"].pop()
    with pytest.raises(ValueError, match="inconsistent"):
        parse_submission_rows(data, cik="789019")


@pytest.mark.asyncio
async def test_catalogue_collects_recent_and_historical_shards():
    class Client:
        def normalize_cik(self, cik): return str(cik).zfill(10)
        async def submissions(self, cik):
            data = payload()
            data["filings"]["files"] = [{"name": "old.json", "filingFrom": "2010-01-01", "filingTo": "2012-12-31"}]
            return data
        async def submissions_file(self, name):
            return {"filings": {"recent": {k: [v[0]] for k, v in {
                "accessionNumber": ["0000789019-11-000001"], "filingDate": ["2011-02-01"],
                "reportDate": ["2010-12-31"], "acceptanceDateTime": ["20110201120000"],
                "form": ["10-K"], "primaryDocument": ["old.htm"]}.items()}}}
    result = await SECFilingCatalogueService(Client()).collect(
        cik="789019", filed_from=date(2010, 1, 1), filed_to=date(2012, 12, 31), forms=("10-K",))
    assert result["filing_count"] == 1
    assert result["shards_fetched"] == ["old.json"]



@pytest.mark.parametrize(
    "accession",
    [
        "000078901923000010",
        "0000789019-23-00001",
        "0000789019-23-000010-extra",
        "0000320193-23-000010",
        78901923000010,
    ],
)
def test_invalid_or_foreign_accessions_are_skipped(accession):
    data = payload()
    data["filings"]["recent"]["accessionNumber"] = [accession]
    for field in ("filingDate", "reportDate", "acceptanceDateTime", "form", "primaryDocument"):
        data["filings"]["recent"][field] = [data["filings"]["recent"][field][0]]
    assert parse_submission_rows(data, cik="789019") == []


@pytest.mark.parametrize(
    "document",
    [
        "../outside.htm",
        r"..\\outside.htm",
        r"folder\\filing.htm",
        "%2e%2e%2foutside.htm",
        "https://example.test/filing.htm",
        "filing.htm?next=outside",
        "filing.htm#fragment",
        "",
    ],
)
def test_unsafe_primary_document_names_are_skipped(document):
    data = payload()
    data["filings"]["recent"]["accessionNumber"] = [data["filings"]["recent"]["accessionNumber"][0]]
    for field in ("filingDate", "reportDate", "acceptanceDateTime", "form"):
        data["filings"]["recent"][field] = [data["filings"]["recent"][field][0]]
    data["filings"]["recent"]["primaryDocument"] = [document]
    assert parse_submission_rows(data, cik="789019") == []
