from app.providers.sec import xbrl_instance


def assert_raises(exception_type, expected_text, operation):
    try:
        operation()
    except exception_type as exc:
        assert expected_text in str(exc)
    else:
        raise AssertionError(f"Expected {exception_type.__name__}")


XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024"
      xmlns:dei="http://xbrl.sec.gov/dei/2024"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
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
    parsed = xbrl_instance.parse_xbrl_instance(XML)

    assert len(parsed.contexts) == 2
    duration = parsed.contexts[0]
    assert duration.period.start.isoformat() == "2023-07-01"
    assert duration.period.end.isoformat() == "2024-06-30"
    assert duration.dimensions[0].axis == "{http://fasb.org/us-gaap/2024}StatementBusinessSegmentsAxis"
    assert duration.dimensions[0].member == "{http://fasb.org/us-gaap/2024}CloudMember"
    assert duration.dimensions[0].kind == "EXPLICIT"

    instant = parsed.contexts[1]
    assert instant.period.instant.isoformat() == "2024-06-30"
    assert instant.dimensions[0].kind == "TYPED"
    assert "Cloud" in instant.dimensions[0].member

    units = {unit.unit_id: unit for unit in parsed.units}
    assert units["USD"].measures == ("{http://www.xbrl.org/2003/iso4217}USD",)
    assert units["USDPerShare"].numerator == ("{http://www.xbrl.org/2003/iso4217}USD",)
    assert units["USDPerShare"].denominator == ("{http://www.xbrl.org/2003/instance}shares",)

    fact = parsed.facts[0]
    assert fact.concept == "{http://fasb.org/us-gaap/2024}RevenueFromContractWithCustomerExcludingAssessedTax"
    assert fact.context_id == "FY2024"
    assert fact.value == "245122000000"
    assert fact.decimals == "-6"
    assert parsed.facts[2].is_nil is True




def test_rejects_invalid_fact_accuracy_lexical_values():
    invalid_attributes = [
        (b'decimals="-6"', b'decimals="inf"'),
        (b'decimals="-6"', b'decimals="1_0"'),
        (b'decimals="-6"', b'decimals="1 0"'),
        (b'decimals="-6"', b'precision="-1"'),
        (b'decimals="-6"', b'precision="1_0"'),
    ]
    for valid, invalid in invalid_attributes:
        xml = XML.replace(valid, invalid, 1)
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "invalid",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_accepts_non_negative_zero_precision_and_exact_accuracy_values():
    precision_xml = XML.replace(
        b'decimals="-6"',
        b'precision="0"',
        1,
    )
    parsed_precision = xbrl_instance.parse_xbrl_instance(precision_xml)
    assert parsed_precision.facts[0].precision == "0"
    assert parsed_precision.facts[0].decimals is None

    exact_xml = XML.replace(b'decimals="-6"', b'decimals="INF"', 1)
    parsed_exact = xbrl_instance.parse_xbrl_instance(exact_xml)
    assert parsed_exact.facts[0].decimals == "INF"

def test_rejects_fact_with_both_decimals_and_precision():
    xml = XML.replace(
        b'decimals="-6"',
        b'decimals="-6" precision="6"',
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "both decimals and precision",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )

def test_rejects_doctype_and_entity_declarations():
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "DTD and entity",
        lambda: xbrl_instance.parse_xbrl_instance(b'<!DOCTYPE x [<!ENTITY x "boom">]><xbrl/>'),
    )


def test_rejects_oversized_document():
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "size limit",
        lambda: xbrl_instance.parse_xbrl_instance(b"<xbrl/>", max_bytes=3),
    )


def test_rejects_empty_fact_context_reference():
    xml = XML.replace(b'contextRef="FY2024"', b'contextRef=""', 1)
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Invalid XML NCName",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_unknown_context_reference():
    xml = b'<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:us-gaap="urn:us-gaap"><us-gaap:Revenue contextRef="missing">12</us-gaap:Revenue></xbrli:xbrl>'
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unknown context",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_invalid_period():
    xml = b"""<xbrl xmlns="http://www.xbrl.org/2003/instance"><context id="bad"><entity><identifier scheme="x">1</identifier></entity>
    <period><startDate>2024-12-31</startDate><endDate>2024-01-01</endDate></period>
    </context></xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "starts after",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )



def test_rejects_non_xbrl_xml_root():
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "not an XBRL instance",
        lambda: xbrl_instance.parse_xbrl_instance(b"<root/>"),
    )


def test_rejects_unbound_prefix_in_dimension_qname():
    xml = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
    xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
    <xbrli:context id="bad"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>
    <xbrli:segment><xbrldi:explicitMember dimension="missing:Axis">missing:Member</xbrldi:explicitMember>
    </xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2024-12-31</xbrli:instant>
    </xbrli:period></xbrli:context></xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Unbound or invalid QName",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_ambiguous_context_period_shapes():
    invalid_periods = [
        "<instant>2024-12-31</instant><startDate>2024-01-01</startDate><endDate>2024-12-31</endDate>",
        "<instant>2024-12-31</instant><instant>2024-12-30</instant>",
        "<startDate>2024-01-01</startDate>",
        "<startDate>2024-01-01</startDate><endDate>2024-12-31</endDate><endDate>2024-12-30</endDate>",
    ]
    for period_content in invalid_periods:
        xml = (
            '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance">'
            '<xbrli:context id="bad"><xbrli:entity>'
            '<xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier>'
            '</xbrli:entity><xbrli:period>'
            f"{period_content}"
            '</xbrli:period></xbrli:context></xbrli:xbrl>'
        ).encode()
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "unsupported XBRL instance content",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_non_schema_xsi_nil_boolean_lexical_values():
    xml = XML.replace(b'xsi:nil="true"', b'xsi:nil="TRUE"')
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "invalid xsi:nil",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_non_whitespace_text_in_context_and_period_containers():
    malformed = [
        XML.replace(b'<context id="FY2024">', b'<context id="FY2024">unexpected', 1),
        XML.replace(b'<period><instant>2024-06-30</instant></period>',
                    b'<period><instant>2024-06-30</instant>unexpected</period>', 1),
    ]
    for xml in malformed:
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "unsupported XBRL instance content",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_non_whitespace_text_in_entity_and_unit_containers():
    malformed = [
        XML.replace(b'<entity><identifier', b'<entity>unexpected<identifier', 1),
        XML.replace(b'<unit id="USD"><measure>', b'<unit id="USD">unexpected<measure>', 1),
    ]
    for xml in malformed:
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "unsupported XBRL instance content",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )
    numerator_xml = XML.replace(
        b'<unitNumerator><measure>', b'<unitNumerator>unexpected<measure>', 1
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Unit contains unsupported content",
        lambda: xbrl_instance.parse_xbrl_instance(numerator_xml),
    )


def test_rejects_non_whitespace_tail_text_between_unit_measures():
    xml = XML.replace(
        b'<measure>iso4217:USD</measure>',
        b'<measure>iso4217:USD</measure>unexpected',
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Unit contains unsupported XBRL instance content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_unclassified_context_segment_content():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <xbrli:context id="unclassified">
        <xbrli:entity>
          <xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier>
          <xbrli:segment><custom:BusinessUnit>Cloud</custom:BusinessUnit></xbrli:segment>
        </xbrli:entity>
        <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
      </xbrli:context>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unsupported segment content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_dimension_local_name_in_wrong_namespace():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <xbrli:context id="unclassified">
        <xbrli:entity>
          <xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier>
          <xbrli:segment><custom:explicitMember dimension="custom:Axis">custom:Member</custom:explicitMember></xbrli:segment>
        </xbrli:entity>
        <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
      </xbrli:context>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unsupported segment content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_foreign_namespace_context_structure():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <xbrli:context id="spoofed">
        <custom:entity><custom:identifier scheme="https://www.sec.gov/CIK">0000000001</custom:identifier></custom:entity>
        <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
      </xbrli:context>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unsupported XBRL instance content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_foreign_namespace_period_elements():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <xbrli:context id="bad">
        <xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
        <xbrli:period><custom:instant>2024-12-31</custom:instant></xbrli:period>
      </xbrli:context>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unsupported XBRL instance content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_ignores_foreign_namespace_unit_and_rejects_fact_reference():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy"
      xmlns:us-gaap="https://example.test/us-gaap">
      <xbrli:context id="FY"><xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></xbrli:context>
      <custom:unit id="USD"><custom:measure>USD</custom:measure></custom:unit>
      <us-gaap:Revenue contextRef="FY" unitRef="USD">12</us-gaap:Revenue>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unknown unit",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_foreign_namespace_segment_even_when_xbrli_segment_is_absent():
    xml = b"""<xbrli:xbrl
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <xbrli:context id="spoofed">
        <xbrli:entity>
          <xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier>
          <custom:segment><custom:explicitMember dimension="custom:Axis">custom:Member</custom:explicitMember></custom:segment>
        </xbrli:entity>
        <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
      </xbrli:context>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "unsupported XBRL instance content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )



def test_rejects_nested_xbrli_context_inside_tuple_fact():
    xml = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="https://example.test/us-gaap">
      <us-gaap:Tuple contextRef="spoofed">
        <xbrli:context id="spoofed">
          <xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
          <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
        </xbrli:context>
        <us-gaap:Revenue contextRef="spoofed" unitRef="USD">12</us-gaap:Revenue>
      </us-gaap:Tuple>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "direct child of the instance root",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_nested_xbrli_unit_inside_extension_element():
    xml = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:custom="https://example.test/taxonomy">
      <custom:wrapper>
        <xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
      </custom:wrapper>
    </xbrli:xbrl>"""
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "direct child of the instance root",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_clark_notation_as_dimension_qname_lexical_value():
    xml = XML.replace(
        b'dimension="us-gaap:StatementBusinessSegmentsAxis"',
        b'dimension="{http://fasb.org/us-gaap/2024}StatementBusinessSegmentsAxis"',
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Invalid QName lexical value",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_invalid_ncname_characters_in_qname_values():
    invalid_values = [
        (b'dimension="us-gaap:StatementBusinessSegmentsAxis"', b'dimension="us-gaap:1InvalidAxis"'),
        (b'>us-gaap:CloudMember</xbrldi:explicitMember>', b'>us-gaap:Bad/Member</xbrldi:explicitMember>'),
        (b'<measure>iso4217:USD</measure>', b'<measure>iso4217:1USD</measure>'),
    ]
    for valid, invalid in invalid_values:
        xml = XML.replace(valid, invalid, 1)
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "Invalid QName lexical value",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_multiple_colons_in_qname_lexical_value():
    xml = XML.replace(
        b"iso4217:USD",
        b"iso4217:currency:USD",
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Invalid QName lexical value",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_nested_markup_in_identifier_and_period_simple_content():
    malformed_documents = [
        XML.replace(
            b"<identifier scheme=\"https://www.sec.gov/CIK\">0000789019</identifier>",
            b"<identifier scheme=\"https://www.sec.gov/CIK\">0000<us-gaap:Part>789019</us-gaap:Part></identifier>",
            1,
        ),
        XML.replace(
            b"<instant>2024-06-30</instant>",
            b"<instant>2024-<us-gaap:Part>06</us-gaap:Part>-30</instant>",
            1,
        ),
    ]
    for xml in malformed_documents:
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "must contain text only",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_nested_markup_in_explicit_member_qname():
    xml = XML.replace(
        b">us-gaap:CloudMember</xbrldi:explicitMember>",
        b">us-gaap:<us-gaap:Part>CloudMember</us-gaap:Part></xbrldi:explicitMember>",
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "must contain text only",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_nested_markup_in_unit_measure_qname():
    xml = XML.replace(
        b"<measure>iso4217:USD</measure>",
        b"<measure>iso4217:<us-gaap:Part>USD</us-gaap:Part></measure>",
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "must contain text only",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_multiple_typed_dimension_value_elements():
    xml = XML.replace(
        b"<us-gaap:Product>Cloud</us-gaap:Product>",
        b"<us-gaap:Product>Cloud</us-gaap:Product><us-gaap:Region>Global</us-gaap:Region>",
        1,
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "malformed typed dimension content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )



def test_rejects_text_content_in_nil_fact():
    xml = XML.replace(
        b'<us-gaap:SomeNilFact contextRef="Instant2024" unitRef="USD" xsi:nil="true"/>',
        b'<us-gaap:SomeNilFact contextRef="Instant2024" unitRef="USD" xsi:nil="true">123</us-gaap:SomeNilFact>',
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Nil fact must not contain content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_rejects_child_elements_in_nil_fact():
    xml = XML.replace(
        b'<us-gaap:SomeNilFact contextRef="Instant2024" unitRef="USD" xsi:nil="true"/>',
        b'<us-gaap:SomeNilFact contextRef="Instant2024" unitRef="USD" xsi:nil="true"><us-gaap:Part>123</us-gaap:Part></us-gaap:SomeNilFact>',
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Nil fact must not contain content",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )



def test_rejects_invalid_nil_lexical_value_on_tuple_with_children():
    xml = XML.replace(
        b'</xbrl>',
        b'<us-gaap:Tuple contextRef="Instant2024" xsi:nil="TRUE"><us-gaap:Part>1</us-gaap:Part></us-gaap:Tuple></xbrl>',
    )
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "invalid xsi:nil",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )



def test_rejects_unsupported_period_date_representations():
    unsupported_dates = [
        b"20240101",
        b"2024-W01-1",
        b"2024-1-01",
        b"2024-01-1",
        # XML Schema date permits timezone suffixes, but the persisted
        # date-only model cannot preserve their semantics.
        b"2024-01-01Z",
        # XBRL-XML permits datetime period values, which are not represented
        # by the current date-only persistence model.
        b"2024-01-01T00:00:00",
    ]
    for invalid in unsupported_dates:
        instant_xml = XML.replace(
            b"<instant>2024-06-30</instant>",
            b"<instant>" + invalid + b"</instant>",
            1,
        )
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "Invalid instant",
            lambda xml=instant_xml: xbrl_instance.parse_xbrl_instance(xml),
        )

        start_xml = XML.replace(
            b"<startDate>2023-07-01</startDate>",
            b"<startDate>" + invalid + b"</startDate>",
            1,
        )
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "Invalid startDate",
            lambda xml=start_xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_invalid_xml_ids_and_idrefs():
    malformed_documents = [
        XML.replace(b'id="FY2024"', b'id="FY 2024"', 1),
        XML.replace(b'id="USD"', b'id="1USD"', 1),
        XML.replace(b'contextRef="FY2024"', b'contextRef="FY 2024"', 1),
        XML.replace(b'unitRef="USD"', b'unitRef="USD:currency"', 1),
    ]
    for xml in malformed_documents:
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "Invalid XML NCName",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )


def test_rejects_duplicate_xml_ids_across_context_and_unit_elements():
    xml = XML.replace(b'id="FY2024"', b'id="USD"', 1)
    assert_raises(
        xbrl_instance.SECXBRLParseError,
        "Duplicate XML ID",
        lambda: xbrl_instance.parse_xbrl_instance(xml),
    )


def test_accepts_unicode_xml_ncname_for_context_id_and_reference():
    xml = XML.replace(b'id="FY2024"', 'id="FY\u00c9tude"'.encode(), 1).replace(
        b'contextRef="FY2024"', 'contextRef="FY\u00c9tude"'.encode(), 1
    )
    parsed = xbrl_instance.parse_xbrl_instance(xml)
    assert parsed.facts[0].context_id == "FY\u00c9tude"


def test_rejects_whitespace_padded_context_and_unit_ids():
    malformed_documents = [
        XML.replace(b'id="FY2024"', b'id=" FY2024 "', 1),
        XML.replace(b'id="USD"', b'id="USD "', 1),
    ]
    for xml in malformed_documents:
        assert_raises(
            xbrl_instance.SECXBRLParseError,
            "Invalid XML NCName",
            lambda xml=xml: xbrl_instance.parse_xbrl_instance(xml),
        )
