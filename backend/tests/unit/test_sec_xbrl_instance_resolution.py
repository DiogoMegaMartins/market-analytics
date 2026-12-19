import json
from hashlib import sha256

import pytest

from app.services.business_quality.sec_xbrl_instance import (
    SECFilingXBRLInstanceResolver,
    _accession_path,
    _index_xml_candidates,
    _is_xbrl_instance,
)

INSTANCE = b'<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"></xbrli:xbrl>'
LINKBASE = b'<link:linkbase xmlns:link="http://www.xbrl.org/2003/linkbase"></link:linkbase>'


class Response:
    def __init__(self, content):
        self.content = content


class FakeSECClient:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    @staticmethod
    def normalize_cik(cik):
        value = str(cik).strip()
        if not value.isdigit() or len(value) > 10:
            raise ValueError("CIK must contain at most 10 digits")
        return value.zfill(10)

    async def _get_response(self, url):
        self.urls.append(url)
        return Response(self.responses[url])


def test_accession_path_requires_canonical_accession():
    assert _accession_path("0000789019-24-000020") == "000078901924000020"
    with pytest.raises(ValueError, match="accession"):
        _accession_path("../../index")


def test_index_candidates_only_accept_safe_xml_filenames():
    candidates = _index_xml_candidates({
        "directory": {"item": [
            {"name": "report.htm", "size": "100"},
            {"name": "instance.xml", "size": "200"},
            {"name": "../escape.xml", "size": "1"},
            {"name": "nested/escape.xml", "size": "1"},
            {"name": "instance.xml?download=1", "size": "1"},
            {"name": "instance file.xml", "size": "1"},
        ]}
    })
    assert candidates == [("instance.xml", 200)]


def test_rejects_malformed_xml_after_a_valid_xbrl_root():
    malformed = b'<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"><xbrli:context>'
    assert _is_xbrl_instance(INSTANCE)
    assert not _is_xbrl_instance(malformed)


def test_rejects_non_instance_and_dtd_xml():
    assert not _is_xbrl_instance(LINKBASE)
    assert not _is_xbrl_instance(
        b'<!DOCTYPE x [<!ENTITY x "boom">]>'
        b'<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"/>'
    )


def test_rejects_unexpected_index_item_structure():
    with pytest.raises(TypeError, match="unexpected structure"):
        _index_xml_candidates({"directory": {"item": "not-a-list"}})


@pytest.mark.asyncio
async def test_resolves_single_xbrl_instance_and_hashes_source():
    base = "https://www.sec.gov/Archives/edgar/data/789019/000078901924000020"
    index_url = f"{base}/index.json"
    responses = {
        index_url: json.dumps({"directory": {"item": [
            {"name": "report.htm", "size": "100"},
            {"name": "report_cal.xml", "size": "100"},
            {"name": "instance.xml", "size": str(len(INSTANCE))},
        ]}}).encode(),
        f"{base}/report_cal.xml": LINKBASE,
        f"{base}/instance.xml": INSTANCE,
    }
    client = FakeSECClient(responses)
    result = await SECFilingXBRLInstanceResolver(client).resolve(
        cik="789019", accession_number="0000789019-24-000020"
    )
    assert result.cik == "0000789019"
    assert result.filename == "instance.xml"
    assert result.url == f"{base}/instance.xml"
    assert result.index_url == index_url
    assert result.content == INSTANCE
    assert result.sha256 == sha256(INSTANCE).hexdigest()
    assert result.byte_count == len(INSTANCE)


@pytest.mark.asyncio
async def test_rejects_ambiguous_xbrl_instances():
    base = "https://www.sec.gov/Archives/edgar/data/789019/000078901924000020"
    index_url = f"{base}/index.json"
    responses = {
        index_url: json.dumps({"directory": {"item": [
            {"name": "one.xml"}, {"name": "two.xml"}
        ]}}).encode(),
        f"{base}/one.xml": INSTANCE,
        f"{base}/two.xml": INSTANCE,
    }
    with pytest.raises(ValueError, match="exactly one"):
        await SECFilingXBRLInstanceResolver(FakeSECClient(responses)).resolve(
            cik="789019", accession_number="0000789019-24-000020"
        )


@pytest.mark.asyncio
async def test_rejects_oversized_index_before_parsing():
    class OversizedClient(FakeSECClient):
        async def _get_response(self, url):
            return Response(b"x" * 20)

    resolver = SECFilingXBRLInstanceResolver(OversizedClient({}), max_index_bytes=10)
    with pytest.raises(ValueError, match="index exceeds"):
        await resolver.resolve(cik="789019", accession_number="0000789019-24-000020")
