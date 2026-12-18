import datetime

import pytest

import app.providers.sec.xbrl_instance as xbrl_instance


XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024"
      xmlns:dei="http://xbrl.sec.gov/dei/2024"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <context id="FY2024">
    <entity><identifier scheme="https://www.sec.gov/CIK">0000789019</identifier>
      <segment><xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">us-gaap:CloudMember</xbrldi:explicitMember></segment>
    </entity>
    <period><startDate>2023-07-01</startDate><endDate>2024-06-30</endDate></period>
  </context>
  <context id="Instant2024">
    <entity><identifier scheme="https://www.sec.gov/CIK">0000789019</identifier></entity>
    <period><instant>2024-06-30</instant></period>
    <scenario><xbrldi:typedMember dimension="us-gaap:ProductOrServiceAxis"><us-gaap:Product>Cloud</us-gaap:Product></xbrldi:typedMember></scenario>
  </context>
  <unit id="USD"><measure>iso4217:USD</measure></unit>
  <unit id="USDPerShare"><divide><unitNumerator><measure>iso4217:USD</measure></unitNumerator><unitDenominator><measure>xbrli:shares</measure></unitDenominator></divide></unit>
  <us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax contextRef="FY2024" unitRef="USD" decimals="-6">245122000000</us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax>
  <us-gaap:Assets contextRef="Instant2024" unitRef="USD" decimals="-3">512000000000</us-gaap:Assets>
  <us-gaap:SomeNilFact contextRef="Instant2024" unitRef="USD" xsi:nil="true"/>
</xbrl>"""


def test_parses_duration_instant_dimensions_and_units():
    parsed = xbrl_instance.xbrl_instance.parse_xbrl_instance(XML)

    assert len(parsed.contexts) == 2
    duration = parsed.contexts[0]
    assert duration.period.start == datetime.date(2023, 7, 1)
    assert duration.period.end == datetime.date(2024, 6, 30)
    assert duration.dimensions[0].axis == "us-gaap:StatementBusinessSegmentsAxis"
    assert duration.dimensions[0].member == "us-gaap:CloudMember"
    assert duration.dimensions[0].kind == "EXPLICIT"

    instant = parsed.contexts[1]
    assert instant.period.instant == datetime.date(2024, 6, 30)
    assert instant.dimensions[0].kind == "TYPED"
    assert "Cloud" in instant.dimensions[0].member

    units = {unit.unit_id: unit for unit in parsed.units}
    assert units["USD"].measures == ("iso4217:USD",)
    assert units["USDPerShare"].numerator == ("iso4217:USD",)
    assert units["USDPerShare"].denominator == ("xbrli:shares",)

    fact = parsed.facts[0]
    assert fact.concept == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert fact.context_id == "FY2024"
    assert fact.value == "245122000000"
    assert fact.decimals == "-6"
    assert parsed.facts[2].is_nil is True


def test_rejects_doctype_and_entity_declarations():
    with pytest.raises(xbrl_instance.xbrl_instance.SECXBRLParseError, match="DTD and entity"):
        xbrl_instance.parse_xbrl_instance(b'<!DOCTYPE x [<!ENTITY x "boom">]><xbrl/>')


def test_rejects_oversized_document():
    with pytest.raises(xbrl_instance.SECXBRLParseError, match="size limit"):
        xbrl_instance.parse_xbrl_instance(b"<xbrl/>", max_bytes=3)


def test_rejects_unknown_context_reference():
    xml = b'<xbrl><us-gaap:Revenue contextRef="missing">12</us-gaap:Revenue></xbrl>'
    with pytest.raises(xbrl_instance.SECXBRLParseError, match="unknown context"):
        xbrl_instance.parse_xbrl_instance(xml)


def test_rejects_invalid_period():
    xml = b"""<xbrl><context id="bad"><entity><identifier scheme="x">1</identifier></entity>
    <period><startDate>2024-12-31</startDate><endDate>2024-01-01</endDate></period>
    </context></xbrl>"""
    with pytest.raises(xbrl_instance.SECXBRLParseError, match="starts after"):
        xbrl_instance.parse_xbrl_instance(xml)
