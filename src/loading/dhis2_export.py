"""Exportation et validation d'indicateurs agrégés DHIS2 (dataValueSets JSON et IHE ADX XML)."""

from __future__ import annotations

import base64
import json
import logging
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from src.loading.schemas import Dhis2ExportSummary

logger = logging.getLogger(__name__)

ADX_NAMESPACE: str = "urn:ihe:qrph:adx:2015"
DEFAULT_DHIS2_EXPORT_DIR: Path = Path("data/gold/fhir/dhis2_exports")
FORBIDDEN_PUBLIC_HOSTS: frozenset[str] = frozenset({"play.dhis2.org", "play.im.dhis2.org"})


def _extract_district_and_period(mr: dict[str, Any]) -> tuple[str, str, str]:
    """Extrait `(district_code, dhis2_yyyymm, iso_period_start)` depuis un `MeasureReport`."""
    period_start = str(mr.get("period", {}).get("start") or "")[:10]
    dhis2_period = period_start[:7].replace("-", "") if len(period_start) >= 7 else ""

    district_code = ""
    meta_source = str(mr.get("meta", {}).get("source") or "")
    # On récupère prioritairement l'identifiant district depuis les tags/source ou subject
    for tag in mr.get("meta", {}).get("tag", []):
        if isinstance(tag, dict) and tag.get("code") == "source-file":
            break
    # Lecture directe depuis la clé métier si encodée dans source_id ou subject.reference
    subj_ref = str(mr.get("subject", {}).get("reference") or "")
    district_code = subj_ref.split("/", 1)[-1] if "/" in subj_ref else subj_ref
    if not district_code and meta_source:
        district_code = meta_source
    return district_code, dhis2_period, period_start


def _build_org_id_to_district_map(validated_dir: Path) -> dict[str, str]:
    """Construit la correspondance `{Organization.id: district_code}` depuis les Bundles validés."""
    mapping: dict[str, str] = {}
    bundles_dir = Path(validated_dir) / "bundles"
    if not bundles_dir.exists():
        return mapping
    for bfile in sorted(bundles_dir.glob("*.json")):
        data = json.loads(bfile.read_text(encoding="utf-8"))
        for entry in data.get("entry", []):
            res = entry.get("resource") if isinstance(entry, dict) else None
            if not isinstance(res, dict) or res.get("resourceType") != "Organization":
                continue
            org_id = str(res.get("id") or "")
            for ident in res.get("identifier", []):
                if (
                    isinstance(ident, dict)
                    and str(ident.get("system") or "").endswith("/sid/district")
                    and ident.get("value")
                ):
                    mapping[org_id] = str(ident["value"])
                    break
    return mapping


def validate_dhis2_data_value_sets(payload: dict[str, Any]) -> tuple[bool, list[str]]:
    """Valide structurellement un payload DHIS2 `dataValueSets` JSON (incluant INV-04)."""
    errors: list[str] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("dataValues"), list):
        return False, ["Champ obligatoire 'dataValues' (liste) manquant."]

    serialized = json.dumps(payload, ensure_ascii=False)
    if "Patient/" in serialized or "TG-MPI-" in serialized or "TG-NNI-" in serialized:
        errors.append("Violation INV-04 : identifiant patient détecté dans l'export DHIS2 agrégé.")

    required_keys = ("dataElement", "period", "orgUnit", "value")
    for idx, item in enumerate(payload["dataValues"]):
        if not isinstance(item, dict):
            errors.append(f"dataValues[{idx}] n'est pas un objet JSON.")
            continue
        for key in required_keys:
            if not item.get(key) and item.get(key) != "0":
                errors.append(f"dataValues[{idx}].{key} manquant.")
        period = str(item.get("period") or "")
        if len(period) != 6 or not period.isdigit():
            errors.append(f"dataValues[{idx}].period invalide : '{period}'.")

    return len(errors) == 0, errors


def validate_adx_xml(xml_text: str) -> tuple[bool, list[str]]:
    """Valide structurellement un document XML IHE ADX (`urn:ihe:qrph:adx:2015`, INV-04)."""
    errors: list[str] = []
    if "Patient/" in xml_text or "TG-MPI-" in xml_text or "TG-NNI-" in xml_text:
        errors.append("Violation INV-04 : identifiant patient détecté dans le XML ADX.")

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        return False, [f"XML ADX malformé : {exc}"]

    expected_root = f"{{{ADX_NAMESPACE}}}adx"
    if root.tag != expected_root:
        errors.append(f"Racine ADX attendue '{expected_root}', reçue '{root.tag}'.")

    groups = root.findall(f"{{{ADX_NAMESPACE}}}group")
    if not groups:
        errors.append("Aucun élément <group> trouvé dans le document ADX.")
    for idx, grp in enumerate(groups):
        if not grp.attrib.get("orgUnit") or not grp.attrib.get("period"):
            errors.append(f"group[{idx}] sans attribut orgUnit ou period.")
        dvs = grp.findall(f"{{{ADX_NAMESPACE}}}dataValue")
        if not dvs:
            errors.append(f"group[{idx}] sans aucun élément <dataValue>.")
        for dv in dvs:
            if not dv.attrib.get("dataElement") or "value" not in dv.attrib:
                errors.append(f"dataValue incomplet dans group[{idx}].")

    return len(errors) == 0, errors


def export_measure_reports_to_dhis2(
    validated_dir: Path = Path("data/gold/fhir/validated"),
    output_dir: Path = DEFAULT_DHIS2_EXPORT_DIR,
) -> Dhis2ExportSummary:
    """Génère et valide `dhis2_data_value_sets.json` et `dhis2_adx_report.xml` depuis les `MeasureReport`."""
    val_dir = Path(validated_dir)
    mr_dir = val_dir / "measure_reports"
    if not mr_dir.exists():
        raise FileNotFoundError(f"Répertoire des MeasureReport validés introuvable : {mr_dir}")

    org_to_district = _build_org_id_to_district_map(val_dir)
    data_values: list[dict[str, str]] = []
    adx_groups: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)

    for bfile in sorted(mr_dir.glob("*.json")):
        bundle = json.loads(bfile.read_text(encoding="utf-8"))
        for entry in bundle.get("entry", []):
            res = entry.get("resource") if isinstance(entry, dict) else None
            if not isinstance(res, dict) or res.get("resourceType") != "MeasureReport":
                continue
            raw_org_id, dhis2_period, period_start = _extract_district_and_period(res)
            org_unit = org_to_district.get(raw_org_id, raw_org_id)
            adx_period = f"{period_start}/P1M"

            for grp in res.get("group", []):
                codings = grp.get("code", {}).get("coding", [])
                de_code = str(codings[0].get("code") or "") if codings else ""
                pop_list = grp.get("population", [])
                if pop_list and isinstance(pop_list[0], dict) and "count" in pop_list[0]:
                    val_str = str(int(pop_list[0]["count"]))
                else:
                    val_str = str(int(round(float(grp.get("measureScore", {}).get("value", 0)))))

                data_values.append(
                    {
                        "dataElement": de_code,
                        "period": dhis2_period,
                        "orgUnit": org_unit,
                        "categoryOptionCombo": "COC_DEFAULT",
                        "attributeOptionCombo": "AOC_DEFAULT",
                        "value": val_str,
                    }
                )
                adx_groups[(org_unit, adx_period)].append((de_code, val_str))

    data_values.sort(key=lambda d: (d["period"], d["orgUnit"], d["dataElement"]))

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Export DHIS2 dataValueSets JSON
    dvs_payload: dict[str, Any] = {
        "dataSet": "DS_TOGO_PRIORITAIRES_MENSUEL",
        "completeDate": "2025-12-31",
        "dataValues": data_values,
    }
    json_valid, json_errors = validate_dhis2_data_value_sets(dvs_payload)
    if not json_valid:
        raise ValueError(f"Export DHIS2 JSON invalide : {json_errors[:3]}")

    json_path = out_dir / "dhis2_data_value_sets.json"
    json_path.write_text(
        json.dumps(dvs_payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # 2. Export IHE ADX XML (urn:ihe:qrph:adx:2015)
    ET.register_namespace("", ADX_NAMESPACE)
    adx_root = ET.Element(
        f"{{{ADX_NAMESPACE}}}adx",
        attrib={"exported": "2025-12-31T23:59:59Z"},
    )
    for org_unit, adx_period in sorted(adx_groups):
        grp_el = ET.SubElement(
            adx_root,
            f"{{{ADX_NAMESPACE}}}group",
            attrib={
                "orgUnit": org_unit,
                "period": adx_period,
                "dataSet": "DS_TOGO_PRIORITAIRES_MENSUEL",
            },
        )
        for de_code, val_str in sorted(adx_groups[(org_unit, adx_period)]):
            ET.SubElement(
                grp_el,
                f"{{{ADX_NAMESPACE}}}dataValue",
                attrib={"dataElement": de_code, "value": val_str},
            )

    ET.indent(adx_root, space="  ")
    adx_xml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + ET.tostring(adx_root, encoding="unicode")
        + "\n"
    )
    adx_valid, adx_errors = validate_adx_xml(adx_xml_text)
    if not adx_valid:
        raise ValueError(f"Export DHIS2 ADX XML invalide : {adx_errors[:3]}")

    adx_xml_path = out_dir / "dhis2_adx_report.xml"
    adx_xml_path.write_text(adx_xml_text, encoding="utf-8")

    districts = {d["orgUnit"] for d in data_values}
    periods = {d["period"] for d in data_values}
    indicators = {d["dataElement"] for d in data_values}

    logger.info(
        "Exports DHIS2 générés : %d valeurs (%d districts, %d périodes, %d indicateurs).",
        len(data_values),
        len(districts),
        len(periods),
        len(indicators),
    )

    return Dhis2ExportSummary(
        data_values_count=len(data_values),
        districts_count=len(districts),
        periods_count=len(periods),
        indicators_count=len(indicators),
        json_path=json_path,
        adx_xml_path=adx_xml_path,
        json_valid=json_valid,
        adx_valid=adx_valid,
    )


def _assert_not_public_dhis2_host(endpoint: str) -> None:
    """Garde-fou interdisant toute écriture sur les serveurs publics de démonstration DHIS2."""
    host = (urlparse(endpoint).hostname or "").lower()
    if host in FORBIDDEN_PUBLIC_HOSTS:
        raise ValueError(
            f"Écriture interdite vers le serveur public DHIS2 '{host}'. "
            "Utilisez exclusivement un serveur local ou mock DHIS2."
        )


def _basic_auth_header(username: str | None, password: str | None) -> dict[str, str]:
    if not username or password is None:
        return {}
    token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def push_dhis2_data_value_sets(
    json_path: Path,
    endpoint: str,
    username: str | None = None,
    password: str | None = None,
    client: httpx.Client | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Envoie `dhis2_data_value_sets.json` vers un serveur/mock DHIS2 (`POST /api/dataValueSets`)."""
    _assert_not_public_dhis2_host(endpoint)
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    ok, errs = validate_dhis2_data_value_sets(payload)
    if not ok:
        raise ValueError(f"Payload dataValueSets invalide avant envoi : {errs[:3]}")

    url = f"{endpoint.rstrip('/')}/api/dataValueSets"
    headers = {"Content-Type": "application/json", **_basic_auth_header(username, password)}
    http_client = client or httpx.Client(timeout=timeout)
    should_close = client is None
    try:
        resp = http_client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if should_close:
            http_client.close()


def push_dhis2_adx(
    adx_xml_path: Path,
    endpoint: str,
    username: str | None = None,
    password: str | None = None,
    client: httpx.Client | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Envoie `dhis2_adx_report.xml` vers un serveur/mock DHIS2 (`POST /api/adx`)."""
    _assert_not_public_dhis2_host(endpoint)
    xml_text = Path(adx_xml_path).read_text(encoding="utf-8")
    ok, errs = validate_adx_xml(xml_text)
    if not ok:
        raise ValueError(f"Document ADX XML invalide avant envoi : {errs[:3]}")

    url = f"{endpoint.rstrip('/')}/api/adx"
    headers = {"Content-Type": "application/xml", **_basic_auth_header(username, password)}
    http_client = client or httpx.Client(timeout=timeout)
    should_close = client is None
    try:
        resp = http_client.post(url, content=xml_text.encode("utf-8"), headers=headers)
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if should_close:
            http_client.close()
