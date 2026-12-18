"""Safe parser for XBRL instance contexts and facts from SEC filing XML.

This module deliberately does not fetch filings or persist records. It provides a
bounded, deterministic parser that can be tested with synthetic filing fixtures.
Inline XBRL HTML and SEC Company Facts JSON are separate input formats.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
import xml.etree.ElementTree


DEFAULT_MAX_BYTES = 50 * 1024 * 1024
_FORBIDDEN_DECLARATION = re.compile(br"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class SECXBRLParseError(ValueError):
    """Raised when an XBRL instance is malformed, unsafe, or internally inconsistent."""


@dataclasses.dataclass(frozen=True)
class XBRLPeriod:
    start: datetime.date | None
    end: datetime.date | None
    instant: datetime.date | None


@dataclasses.dataclass(frozen=True)
class XBRLDimension:
    axis: str
    member: str
    kind: str  # EXPLICIT or TYPED
    location: str  # segment or scenario


@dataclasses.dataclass(frozen=True)
class XBRLContext:
    context_id: str
    entity_scheme: str
    entity_identifier: str
    period: XBRLPeriod
    dimensions: tuple[XBRLDimension, ...]


@dataclasses.dataclass(frozen=True)
class XBRLUnit:
    unit_id: str
    measures: tuple[str, ...]
    numerator: tuple[str, ...] = ()
    denominator: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class XBRLFact:
    concept: str
    context_id: str
    unit_id: str | None
    value: str | None
    decimals: str | None
    precision: str | None
    is_nil: bool


@dataclasses.dataclass(frozen=True)
class XBRLInstance:
    contexts: tuple[XBRLContext, ...]
    units: tuple[XBRLUnit, ...]
    facts: tuple[XBRLFact, ...]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(parent: xml.etree.ElementTree.Element, name: str) -> xml.etree.ElementTree.Element | None:
    return next((node for node in parent if _local_name(node.tag) == name), None)


def _required_text(node: xml.etree.ElementTree.Element | None, label: str) -> str:
    value = "".join(node.itertext()).strip() if node is not None else ""
    if not value:
        raise SECXBRLParseError(f"Missing {label}")
    return value


def _parse_date(value: str, label: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise SECXBRLParseError(f"Invalid {label}: {value!r}") from exc


def _parse_context(node: xml.etree.ElementTree.Element) -> XBRLContext:
    context_id = node.attrib.get("id", "").strip()
    if not context_id:
        raise SECXBRLParseError("Context has no id")
    entity = _child(node, "entity")
    identifier = _child(entity, "identifier") if entity is not None else None
    if identifier is None:
        raise SECXBRLParseError(f"Context {context_id!r} has no entity identifier")
    scheme = identifier.attrib.get("scheme", "").strip()
    entity_id = _required_text(identifier, f"entity identifier for context {context_id}")
    period_node = _child(node, "period")
    if period_node is None:
        raise SECXBRLParseError(f"Context {context_id!r} has no period")
    instant_node = _child(period_node, "instant")
    start_node = _child(period_node, "startDate")
    end_node = _child(period_node, "endDate")
    if instant_node is not None:
        period = XBRLPeriod(None, None, _parse_date(_required_text(instant_node, "instant"), "instant"))
    elif start_node is not None and end_node is not None:
        start = _parse_date(_required_text(start_node, "startDate"), "startDate")
        end = _parse_date(_required_text(end_node, "endDate"), "endDate")
        if start > end:
            raise SECXBRLParseError(f"Context {context_id!r} starts after it ends")
        period = XBRLPeriod(start, end, None)
    else:
        raise SECXBRLParseError(f"Context {context_id!r} has an invalid period")

    dimensions: list[XBRLDimension] = []
    for location in ("segment", "scenario"):
        container = _child(entity, location) if location == "segment" and entity is not None else None
        if location == "scenario":
            container = _child(node, "scenario")
        if container is None:
            continue
        for member in container:
            kind = _local_name(member.tag)
            if kind == "explicitMember":
                dimensions.append(XBRLDimension(
                    axis=member.attrib.get("dimension", ""),
                    member="".join(member.itertext()).strip(),
                    kind="EXPLICIT",
                    location=location,
                ))
            elif kind == "typedMember":
                typed_value = next(iter(member), None)
                dimensions.append(XBRLDimension(
                    axis=member.attrib.get("dimension", ""),
                    member=xml.etree.ElementTree.tostring(typed_value, encoding="unicode") if typed_value is not None else "",
                    kind="TYPED",
                    location=location,
                ))
    if any(not item.axis or not item.member for item in dimensions):
        raise SECXBRLParseError(f"Context {context_id!r} has an incomplete dimension")
    return XBRLContext(context_id, scheme, entity_id, period, tuple(dimensions))


def _measures(node: xml.etree.ElementTree.Element | None) -> tuple[str, ...]:
    if node is None:
        return ()
    return tuple("".join(item.itertext()).strip() for item in node if _local_name(item.tag) == "measure")


def _parse_unit(node: xml.etree.ElementTree.Element) -> XBRLUnit:
    unit_id = node.attrib.get("id", "").strip()
    if not unit_id:
        raise SECXBRLParseError("Unit has no id")
    divide = _child(node, "divide")
    if divide is None:
        measures = _measures(node)
        if not measures:
            raise SECXBRLParseError(f"Unit {unit_id!r} has no measure")
        return XBRLUnit(unit_id, measures)
    numerator_node = _child(divide, "unitNumerator")
    denominator_node = _child(divide, "unitDenominator")
    numerator = _measures(numerator_node)
    denominator = _measures(denominator_node)
    if not numerator or not denominator:
        raise SECXBRLParseError(f"Unit {unit_id!r} has an incomplete divide")
    return XBRLUnit(unit_id, (), numerator, denominator)


def parse_xbrl_instance(xml_bytes: bytes, *, max_bytes: int = DEFAULT_MAX_BYTES) -> XBRLInstance:
    """Parse a plain XBRL instance XML document without network or database access."""
    if not isinstance(xml_bytes, bytes):
        raise TypeError("xml_bytes must be bytes")
    if max_bytes <= 0 or len(xml_bytes) > max_bytes:
        raise SECXBRLParseError("XBRL document exceeds the configured size limit")
    if _FORBIDDEN_DECLARATION.search(xml_bytes):
        raise SECXBRLParseError("DTD and entity declarations are not accepted")
    try:
        root = xml.etree.ElementTree.fromstring(xml_bytes)
    except xml.etree.ElementTree.ParseError as exc:
        raise SECXBRLParseError("Malformed XBRL XML document") from exc

    contexts: dict[str, XBRLContext] = {}
    units: dict[str, XBRLUnit] = {}
    for node in root.iter():
        kind = _local_name(node.tag)
        if kind == "context":
            context = _parse_context(node)
            if context.context_id in contexts:
                raise SECXBRLParseError(f"Duplicate context id: {context.context_id}")
            contexts[context.context_id] = context
        elif kind == "unit":
            unit = _parse_unit(node)
            if unit.unit_id in units:
                raise SECXBRLParseError(f"Duplicate unit id: {unit.unit_id}")
            units[unit.unit_id] = unit

    facts: list[XBRLFact] = []
    structural = {"xbrl", "context", "entity", "identifier", "period", "instant",
                  "startDate", "endDate", "segment", "scenario", "explicitMember",
                  "typedMember", "unit", "measure", "divide", "unitNumerator",
                  "unitDenominator"}
    for node in root.iter():
        context_id = node.attrib.get("contextRef")
        if not context_id or _local_name(node.tag) in structural or list(node):
            continue
        if context_id not in contexts:
            raise SECXBRLParseError(f"Fact references unknown context: {context_id}")
        unit_id = node.attrib.get("unitRef")
        if unit_id is not None and unit_id not in units:
            raise SECXBRLParseError(f"Fact references unknown unit: {unit_id}")
        nil = node.attrib.get("{http://www.w3.org/2001/XMLSchema-instance}nil", "false").lower()
        if nil not in {"true", "false", "1", "0"}:
            raise SECXBRLParseError("Fact has an invalid xsi:nil value")
        value = "".join(node.itertext()).strip() or None
        facts.append(XBRLFact(
            concept=_local_name(node.tag),
            context_id=context_id,
            unit_id=unit_id,
            value=value,
            decimals=node.attrib.get("decimals"),
            precision=node.attrib.get("precision"),
            is_nil=nil in {"true", "1"},
        ))
    return XBRLInstance(tuple(contexts.values()), tuple(units.values()), tuple(facts))
