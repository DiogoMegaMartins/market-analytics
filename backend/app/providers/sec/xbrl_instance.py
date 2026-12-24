"""Safe parser for XBRL instance contexts and facts from SEC filing XML.

This module deliberately does not fetch filings or persist records. It provides a
bounded, deterministic parser that can be tested with synthetic filing fixtures.
Inline XBRL HTML and SEC Company Facts JSON are separate input formats.
"""
from __future__ import annotations  # noqa: I001

from dataclasses import dataclass
from datetime import date
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr


DEFAULT_MAX_BYTES = 50 * 1024 * 1024
XBRLI_NAMESPACE = "http://www.xbrl.org/2003/instance"
XBRLDI_NAMESPACE = "http://xbrl.org/2006/xbrldi"
_FORBIDDEN_DECLARATIONS = (b"<!DOCTYPE", b"<!ENTITY")


class SECXBRLParseError(ValueError):
    """Raised when an XBRL instance is malformed, unsafe, or internally inconsistent."""


@dataclass(frozen=True)
class XBRLPeriod:
    start: date | None
    end: date | None
    instant: date | None


@dataclass(frozen=True)
class XBRLDimension:
    axis: str
    member: str
    kind: str  # EXPLICIT or TYPED
    location: str  # segment or scenario


@dataclass(frozen=True)
class XBRLContext:
    context_id: str
    entity_scheme: str
    entity_identifier: str
    period: XBRLPeriod
    dimensions: tuple[XBRLDimension, ...]


@dataclass(frozen=True)
class XBRLUnit:
    unit_id: str
    measures: tuple[str, ...]
    numerator: tuple[str, ...] = ()
    denominator: tuple[str, ...] = ()


@dataclass(frozen=True)
class XBRLFact:
    concept: str  # Expanded QName: {namespace-uri}local-name
    context_id: str
    unit_id: str | None
    value: str | None
    decimals: str | None
    precision: str | None
    is_nil: bool


@dataclass(frozen=True)
class XBRLInstance:
    contexts: tuple[XBRLContext, ...]
    units: tuple[XBRLUnit, ...]
    facts: tuple[XBRLFact, ...]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xbrli_child(parent: ET.Element | None, name: str) -> ET.Element | None:
    if parent is None:
        return None
    expected_tag = f"{{{XBRLI_NAMESPACE}}}{name}"
    matches = [node for node in parent if node.tag == expected_tag]
    if len(matches) > 1:
        raise SECXBRLParseError(f"Duplicate XBRL instance element: {name}")
    return matches[0] if matches else None


def _validate_xbrli_children(
    parent: ET.Element, allowed_names: set[str], label: str
) -> None:
    allowed_tags = {f"{{{XBRLI_NAMESPACE}}}{name}" for name in allowed_names}
    if (
        (parent.text and parent.text.strip())
        or any(
            child.tag not in allowed_tags or (child.tail and child.tail.strip())
            for child in parent
        )
    ):
        raise SECXBRLParseError(f"{label} contains unsupported XBRL instance content")


def _required_text(node: ET.Element | None, label: str) -> str:
    if node is not None and list(node):
        raise SECXBRLParseError(f"{label} must contain text only")
    value = (node.text or "").strip() if node is not None else ""
    if not value:
        raise SECXBRLParseError(f"Missing {label}")
    return value


def _validate_ncname(value: str, label: str) -> str:
    """Validate an XML NCName used by XBRL ID and IDREF attributes."""
    if not value or ":" in value:
        raise SECXBRLParseError(f"Invalid XML NCName for {label}: {value!r}")
    try:
        parsed = ET.fromstring(f"<{value}/>")
    except ET.ParseError as exc:
        raise SECXBRLParseError(
            f"Invalid XML NCName for {label}: {value!r}"
        ) from exc
    if parsed.tag != value:
        raise SECXBRLParseError(f"Invalid XML NCName for {label}: {value!r}")
    return value


def _parse_date(value: str, label: str) -> date:
    # The persisted period model is date-only. Although XML Schema date
    # permits timezone suffixes and XBRL-XML also permits datetime period
    # values, this parser cannot preserve those temporal semantics. Accept
    # only timezone-free YYYY-MM-DD and fail closed for richer values rather
    # than silently discarding timezone or time-of-day information. This
    # also excludes Python's additional ISO forms (week and compact dates).
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise SECXBRLParseError(f"Invalid {label}: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SECXBRLParseError(f"Invalid {label}: {value!r}") from exc


def _validate_fact_accuracy(value: str | None, label: str, *, non_negative: bool) -> str | None:
    if value is None:
        return None
    lexical = value.strip()
    if lexical == "INF":
        return lexical
    if not re.fullmatch(r"[+-]?[0-9]+", lexical):
        raise SECXBRLParseError(f"Fact has an invalid {label} value")
    if non_negative and int(lexical) < 0:
        raise SECXBRLParseError(f"Fact has an invalid {label} value")
    return lexical


def _expanded_qname(value: str, namespaces: dict[str, str], label: str) -> str:
    """Resolve an XML QName-valued string into its namespace-stable Clark form."""
    lexical = value.strip()
    if not lexical:
        raise SECXBRLParseError(f"Missing {label}")
    # QName-valued XML content uses the XML Schema QName lexical form
    # (NCName or prefix:NCName), never ElementTree's Clark notation.
    if lexical.startswith("{") or lexical.count(":") > 1:
        raise SECXBRLParseError(f"Invalid QName lexical value for {label}: {lexical!r}")
    if ":" in lexical:
        prefix, local = lexical.split(":", 1)
        namespace = namespaces.get(prefix) or (
            "http://www.w3.org/XML/1998/namespace" if prefix == "xml" else None
        )
        if not namespace or not local or any(char.isspace() for char in lexical):
            raise SECXBRLParseError(f"Unbound or invalid QName for {label}: {lexical!r}")
    else:
        if any(char.isspace() for char in lexical):
            raise SECXBRLParseError(f"Invalid QName lexical value for {label}: {lexical!r}")
        namespace = namespaces.get("")

    # Let the XML parser enforce the full XML QName/NCName character grammar,
    # including Unicode name characters, rather than approximating it with ASCII.
    declarations = " ".join(
        f"xmlns{':' + prefix if prefix else ''}={quoteattr(uri)}"
        for prefix, uri in {**namespaces, "xml": "http://www.w3.org/XML/1998/namespace"}.items()
    )
    try:
        ET.fromstring(f"<qname-check {declarations}><{lexical}/></qname-check>")
    except ET.ParseError as exc:
        raise SECXBRLParseError(
            f"Invalid QName lexical value for {label}: {lexical!r}"
        ) from exc
    return f"{{{namespace}}}{lexical.split(':', 1)[1]}" if ":" in lexical and namespace else (
        f"{{{namespace}}}{lexical}" if namespace else lexical
    )


def _parse_context(node: ET.Element, namespaces: dict[str, str]) -> XBRLContext:
    _validate_xbrli_children(node, {"entity", "period", "scenario"}, "Context")
    context_id = node.attrib.get("id", "").strip()
    if not context_id:
        raise SECXBRLParseError("Context has no id")
    _validate_ncname(context_id, "context id")
    entity = _xbrli_child(node, "entity")
    identifier = _xbrli_child(entity, "identifier") if entity is not None else None
    if entity is not None:
        _validate_xbrli_children(entity, {"identifier", "segment"}, "Context entity")
    if identifier is None:
        raise SECXBRLParseError(f"Context {context_id!r} has no entity identifier")
    scheme = identifier.attrib.get("scheme", "").strip()
    entity_id = _required_text(identifier, f"entity identifier for context {context_id}")
    period_node = _xbrli_child(node, "period")
    if period_node is None:
        raise SECXBRLParseError(f"Context {context_id!r} has no period")
    _validate_xbrli_children(period_node, {"instant", "startDate", "endDate"}, "Context period")
    period_children = [child.tag for child in period_node]
    instant_tag = f"{{{XBRLI_NAMESPACE}}}instant"
    start_tag = f"{{{XBRLI_NAMESPACE}}}startDate"
    end_tag = f"{{{XBRLI_NAMESPACE}}}endDate"
    if period_children == [instant_tag]:
        instant_node = _xbrli_child(period_node, "instant")
        period = XBRLPeriod(
            None,
            None,
            _parse_date(_required_text(instant_node, "instant"), "instant"),
        )
    elif sorted(period_children) == sorted([start_tag, end_tag]):
        start_node = _xbrli_child(period_node, "startDate")
        end_node = _xbrli_child(period_node, "endDate")
        start = _parse_date(_required_text(start_node, "startDate"), "startDate")
        end = _parse_date(_required_text(end_node, "endDate"), "endDate")
        if start > end:
            raise SECXBRLParseError(f"Context {context_id!r} starts after it ends")
        period = XBRLPeriod(start, end, None)
    else:
        raise SECXBRLParseError(
            f"Context {context_id!r} has an invalid or ambiguous period"
        )

    dimensions: list[XBRLDimension] = []
    for location in ("segment", "scenario"):
        container = _xbrli_child(entity, location) if location == "segment" and entity is not None else None
        if location == "scenario":
            container = _xbrli_child(node, "scenario")
        if container is None:
            continue
        if container.text and container.text.strip():
            raise SECXBRLParseError(
                f"Context {context_id!r} has unclassified text in {location}"
            )
        for member in container:
            kind = _local_name(member.tag)
            expected_tag = f"{{{XBRLDI_NAMESPACE}}}{kind}"
            if kind not in {"explicitMember", "typedMember"} or member.tag != expected_tag:
                raise SECXBRLParseError(
                    f"Context {context_id!r} has unsupported {location} content"
                )
            if member.tail and member.tail.strip():
                raise SECXBRLParseError(
                    f"Context {context_id!r} has unclassified text in {location}"
                )
            if kind == "explicitMember":
                axis = _expanded_qname(member.attrib.get("dimension", ""), namespaces, "dimension axis")
                member_qname = _expanded_qname(
                    _required_text(member, "dimension member"),
                    namespaces,
                    "dimension member",
                )
                dimensions.append(XBRLDimension(axis, member_qname, "EXPLICIT", location))
            else:
                axis = _expanded_qname(member.attrib.get("dimension", ""), namespaces, "dimension axis")
                typed_children = list(member)
                if (
                    len(typed_children) != 1
                    or (member.text and member.text.strip())
                    or (typed_children[0].tail and typed_children[0].tail.strip())
                ):
                    raise SECXBRLParseError(
                        f"Context {context_id!r} has malformed typed dimension content"
                    )
                typed_xml = ET.tostring(typed_children[0], encoding="unicode")
                dimensions.append(XBRLDimension(axis, typed_xml, "TYPED", location))
    return XBRLContext(context_id, scheme, entity_id, period, tuple(dimensions))


def _measures(node: ET.Element | None, namespaces: dict[str, str]) -> tuple[str, ...]:
    if node is None:
        return ()
    if node.text and node.text.strip():
        raise SECXBRLParseError("Unit contains unsupported content")
    measures = []
    for item in node:
        if item.tag != f"{{{XBRLI_NAMESPACE}}}measure" or (
            item.tail and item.tail.strip()
        ):
            raise SECXBRLParseError("Unit contains unsupported content")
        measures.append(
            _expanded_qname(
                _required_text(item, "unit measure"),
                namespaces,
                "unit measure",
            )
        )
    return tuple(measures)


def _parse_unit(node: ET.Element, namespaces: dict[str, str]) -> XBRLUnit:
    _validate_xbrli_children(node, {"measure", "divide"}, "Unit")
    unit_id = node.attrib.get("id", "").strip()
    if not unit_id:
        raise SECXBRLParseError("Unit has no id")
    _validate_ncname(unit_id, "unit id")
    divide = _xbrli_child(node, "divide")
    if divide is not None and _xbrli_child(node, "measure") is not None:
        raise SECXBRLParseError(f"Unit {unit_id!r} mixes measures and divide")
    if divide is None:
        measures = _measures(node, namespaces)
        if not measures:
            raise SECXBRLParseError(f"Unit {unit_id!r} has no measure")
        return XBRLUnit(unit_id, measures)
    _validate_xbrli_children(divide, {"unitNumerator", "unitDenominator"}, "Unit divide")
    numerator_node = _xbrli_child(divide, "unitNumerator")
    denominator_node = _xbrli_child(divide, "unitDenominator")
    numerator = _measures(numerator_node, namespaces)
    denominator = _measures(denominator_node, namespaces)
    if not numerator or not denominator:
        raise SECXBRLParseError(f"Unit {unit_id!r} has an incomplete divide")
    return XBRLUnit(unit_id, (), numerator, denominator)


def parse_xbrl_instance(xml_bytes: bytes, *, max_bytes: int = DEFAULT_MAX_BYTES) -> XBRLInstance:
    """Parse a plain XBRL instance XML document without network or database access."""
    if not isinstance(xml_bytes, bytes):
        raise TypeError("xml_bytes must be bytes")
    if max_bytes <= 0 or len(xml_bytes) > max_bytes:
        raise SECXBRLParseError("XBRL document exceeds the configured size limit")
    if any(token in xml_bytes.upper() for token in _FORBIDDEN_DECLARATIONS):
        raise SECXBRLParseError("DTD and entity declarations are not accepted")
    try:
        namespaces: dict[str, str] = {}
        for event, item in ET.iterparse(BytesIO(xml_bytes), events=("start-ns",)):
            if event == "start-ns":
                prefix, namespace = item
                previous = namespaces.get(prefix)
                if previous is not None and previous != namespace:
                    raise SECXBRLParseError(f"Namespace prefix is rebound: {prefix!r}")
                namespaces[prefix] = namespace
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise SECXBRLParseError("Malformed XBRL XML document") from exc

    if root.tag != f"{{{XBRLI_NAMESPACE}}}xbrl":
        raise SECXBRLParseError("Document root is not an XBRL instance")

    # XML ID values are NCNames and must be unique across the document,
    # not merely within the context or unit element type.
    xml_ids: set[str] = set()
    for element in root.iter():
        raw_id = element.attrib.get("id")
        if raw_id is None:
            continue
        identifier = _validate_ncname(raw_id.strip(), "id")
        if identifier in xml_ids:
            raise SECXBRLParseError(f"Duplicate XML ID: {identifier}")
        xml_ids.add(identifier)

    contexts: dict[str, XBRLContext] = {}
    units: dict[str, XBRLUnit] = {}
    root_children = set(root)
    for node in root.iter():
        if node.tag == f"{{{XBRLI_NAMESPACE}}}context":
            if node not in root_children:
                raise SECXBRLParseError("XBRL context must be a direct child of the instance root")
            context = _parse_context(node, namespaces)
            if context.context_id in contexts:
                raise SECXBRLParseError(f"Duplicate context id: {context.context_id}")
            contexts[context.context_id] = context
        elif node.tag == f"{{{XBRLI_NAMESPACE}}}unit":
            if node not in root_children:
                raise SECXBRLParseError("XBRL unit must be a direct child of the instance root")
            unit = _parse_unit(node, namespaces)
            if unit.unit_id in units:
                raise SECXBRLParseError(f"Duplicate unit id: {unit.unit_id}")
            units[unit.unit_id] = unit

    facts: list[XBRLFact] = []
    structural = {
        f"{{{XBRLI_NAMESPACE}}}{name}"
        for name in (
            "xbrl", "context", "entity", "identifier", "period", "instant",
            "startDate", "endDate", "segment", "scenario", "unit", "measure",
            "divide", "unitNumerator", "unitDenominator",
        )
    } | {
        f"{{{XBRLDI_NAMESPACE}}}{name}"
        for name in ("explicitMember", "typedMember")
    }
    for node in root.iter():
        context_id = node.attrib.get("contextRef")
        if not context_id or node.tag in structural:
            continue
        _validate_ncname(context_id, "contextRef")
        nil = node.attrib.get("{http://www.w3.org/2001/XMLSchema-instance}nil", "false")
        if nil not in {"true", "false", "1", "0"}:
            raise SECXBRLParseError("Fact has an invalid xsi:nil value")
        if list(node):
            if nil in {"true", "1"}:
                raise SECXBRLParseError("Nil fact must not contain content")
            continue
        if context_id not in contexts:
            raise SECXBRLParseError(f"Fact references unknown context: {context_id}")
        unit_id = node.attrib.get("unitRef")
        if unit_id is not None:
            _validate_ncname(unit_id, "unitRef")
        if unit_id is not None and unit_id not in units:
            raise SECXBRLParseError(f"Fact references unknown unit: {unit_id}")
        if nil in {"true", "1"} and node.text is not None:
            raise SECXBRLParseError("Nil fact must not contain content")
        decimals = _validate_fact_accuracy(
            node.attrib.get("decimals"), "decimals", non_negative=False
        )
        precision = _validate_fact_accuracy(
            node.attrib.get("precision"), "precision", non_negative=True
        )
        if decimals is not None and precision is not None:
            raise SECXBRLParseError("Fact cannot specify both decimals and precision")
        value = "".join(node.itertext()).strip() or None
        facts.append(XBRLFact(
            concept=node.tag,
            context_id=context_id,
            unit_id=unit_id,
            value=value,
            decimals=decimals,
            precision=precision,
            is_nil=nil in {"true", "1"},
        ))
    return XBRLInstance(tuple(contexts.values()), tuple(units.values()), tuple(facts))
