"""Deterministic resolver for plain XBRL instances in SEC filing archives."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from typing import Any
from xml.etree import ElementTree as ET

from app.providers.sec.client import SECClient, SECProviderError

XBRLI_NAMESPACE = "http://www.xbrl.org/2003/instance"
MAX_INDEX_BYTES = 2 * 1024 * 1024
MAX_INSTANCE_BYTES = 50 * 1024 * 1024
MAX_XML_CANDIDATES = 40


@dataclass(frozen=True)
class XBRLInstanceResolution:
    cik: str
    accession_number: str
    filename: str
    url: str
    index_url: str
    content: bytes
    sha256: str

    @property
    def byte_count(self) -> int:
        return len(self.content)


def _accession_path(accession_number: str) -> str:
    value = accession_number.strip()
    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", value):
        raise ValueError("Invalid SEC accession number")
    return value.replace("-", "")


def _index_xml_candidates(payload: dict[str, Any]) -> list[tuple[str, int | None]]:
    directory = payload.get("directory")
    items = directory.get("item") if isinstance(directory, dict) else None
    if not isinstance(items, list):
        raise TypeError("SEC filing index has an unexpected structure")

    candidates: list[tuple[str, int | None]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]*\.xml", name, re.IGNORECASE
        ):
            continue
        if ".." in name:
            continue
        raw_size = item.get("size")
        try:
            size = int(raw_size) if raw_size is not None else None
        except (TypeError, ValueError):
            size = None
        candidates.append((name, size))

    if len(candidates) > MAX_XML_CANDIDATES:
        raise ValueError("SEC filing index contains too many XML candidates")
    if not candidates:
        raise ValueError("SEC filing index contains no XML candidates")
    return candidates


def _is_xbrl_instance(content: bytes) -> bool:
    if not content or re.search(rb"<!\s*(DOCTYPE|ENTITY)", content, re.IGNORECASE):
        return False

    root_tag: str | None = None
    try:
        for event, element in ET.iterparse(BytesIO(content), events=("start", "end")):
            if event == "start" and root_tag is None:
                root_tag = element.tag
                if root_tag != f"{{{XBRLI_NAMESPACE}}}xbrl":
                    return False
            elif event == "end":
                element.clear()
    except ET.ParseError:
        return False
    return root_tag == f"{{{XBRLI_NAMESPACE}}}xbrl"


class SECFilingXBRLInstanceResolver:
    """Resolve and fetch exactly one verified plain XBRL instance per accession."""

    def __init__(
        self,
        client: SECClient | None = None,
        *,
        max_index_bytes: int = MAX_INDEX_BYTES,
        max_instance_bytes: int = MAX_INSTANCE_BYTES,
    ) -> None:
        self.client = client or SECClient()
        self.max_index_bytes = max_index_bytes
        self.max_instance_bytes = max_instance_bytes

    async def resolve(self, *, cik: str, accession_number: str) -> XBRLInstanceResolution:
        padded_cik = self.client.normalize_cik(cik)
        accession_path = _accession_path(accession_number)
        base_url = (
            "https://www.sec.gov/Archives/edgar/data/"
            f"{int(padded_cik)}/{accession_path}"
        )
        index_url = f"{base_url}/index.json"
        index_response = await self.client._get_response(index_url)
        index_bytes = index_response.content
        if len(index_bytes) > self.max_index_bytes:
            raise ValueError("SEC filing index exceeds configured maximum size")
        try:
            index_payload = json.loads(index_bytes)
        except (UnicodeDecodeError, ValueError) as exc:
            raise SECProviderError("SEC filing index was not valid JSON") from exc
        if not isinstance(index_payload, dict):
            raise SECProviderError("SEC filing index has an unexpected structure")

        candidates = _index_xml_candidates(index_payload)
        verified: list[tuple[str, bytes]] = []
        oversized = False
        for filename, declared_size in candidates:
            if declared_size is not None and declared_size > self.max_instance_bytes:
                oversized = True
                continue
            response = await self.client._get_response(f"{base_url}/{filename}")
            content = response.content
            if len(content) > self.max_instance_bytes:
                oversized = True
                continue
            if _is_xbrl_instance(content):
                verified.append((filename, content))

        if len(verified) != 1:
            if not verified and oversized:
                raise ValueError("SEC XBRL instance exceeds configured maximum size")
            raise ValueError(
                "SEC filing must contain exactly one verifiable plain XBRL instance; "
                f"found {len(verified)}"
            )

        filename, content = verified[0]
        return XBRLInstanceResolution(
            cik=padded_cik,
            accession_number=accession_number,
            filename=filename,
            url=f"{base_url}/{filename}",
            index_url=index_url,
            content=content,
            sha256=sha256(content).hexdigest(),
        )
