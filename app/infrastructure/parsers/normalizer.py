"""
Lenient SARIF / SpotBugs XML / DepCheck JSON / Trivy JSON → FindingCreate.
Each file is isolated — one parse failure won't kill the batch.
"""
import hashlib
import json
import logging
import xml.etree.ElementTree as ET
from pathlib import Path

logger = logging.getLogger(__name__)


def parse_file(path: str | Path) -> list[dict]:
    p = Path(path)
    try:
        if p.suffix == ".sarif" or (p.suffix == ".json" and _is_sarif(p)):
            return _parse_sarif(p)
        if p.suffix == ".xml":
            return _parse_spotbugs_xml(p)
        if p.suffix == ".json":
            return _parse_json_generic(p)
    except Exception:
        logger.exception("Failed to parse %s", p)
    return []


def _dedup_hash(rule_id: str, file_path: str, message: str) -> str:
    raw = f"{rule_id}|{file_path}|{message[:200]}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _is_sarif(p: Path) -> bool:
    try:
        with p.open() as f:
            data = json.load(f)
        return "$schema" in data or "runs" in data
    except Exception:
        return False


def _parse_sarif(p: Path) -> list[dict]:
    with p.open() as f:
        data = json.load(f)
    findings = []
    for run in data.get("runs", []):
        tool_name = run.get("tool", {}).get("driver", {}).get("name", "unknown")
        for result in run.get("results", []):
            rule_id = result.get("ruleId") or result.get("rule", {}).get("id", "unknown")
            severity = _sarif_level(result.get("level", "warning"))
            message = result.get("message", {}).get("text", "") if isinstance(result.get("message"), dict) else str(result.get("message", ""))
            locations = result.get("locations", [{}])
            loc = locations[0].get("physicalLocation", {}) if locations else {}
            file_path = loc.get("artifactLocation", {}).get("uri", "")
            line_number = loc.get("region", {}).get("startLine")
            findings.append({
                "rule_id": rule_id,
                "tool": tool_name,
                "severity": severity,
                "message": message,
                "file_path": file_path,
                "line_number": line_number,
                "dedup_hash": _dedup_hash(rule_id, file_path, message),
            })
    return findings


def _parse_spotbugs_xml(p: Path) -> list[dict]:
    tree = ET.parse(p)
    root = tree.getroot()
    findings = []
    for bug in root.findall(".//BugInstance"):
        rule_id = bug.get("type", "unknown")
        severity = _spotbugs_priority(bug.get("priority", "3"))
        message = (bug.findtext("LongMessage") or bug.findtext("ShortMessage") or "")
        src = bug.find("SourceLine")
        file_path = src.get("sourcepath", "") if src is not None else ""
        line_number = int(src.get("start", 0)) if src is not None else None
        findings.append({
            "rule_id": rule_id,
            "tool": "SpotBugs",
            "severity": severity,
            "message": message,
            "file_path": file_path,
            "line_number": line_number,
            "dedup_hash": _dedup_hash(rule_id, file_path, message),
        })
    return findings


def _parse_json_generic(p: Path) -> list[dict]:
    with p.open() as f:
        data = json.load(f)
    # Trivy JSON
    if "Results" in data:
        return _parse_trivy(data)
    # DepCheck JSON
    if "dependencies" in data:
        return _parse_depcheck(data)
    return []


def _parse_trivy(data: dict) -> list[dict]:
    findings = []
    for result in data.get("Results", []):
        for vuln in result.get("Vulnerabilities", []):
            rule_id = vuln.get("VulnerabilityID", "unknown")
            severity = vuln.get("Severity", "medium").lower()
            message = vuln.get("Title") or vuln.get("Description", "")[:200]
            file_path = result.get("Target", "")
            findings.append({
                "rule_id": rule_id,
                "tool": "Trivy",
                "severity": severity,
                "message": message,
                "file_path": file_path,
                "line_number": None,
                "dedup_hash": _dedup_hash(rule_id, file_path, message),
            })
    return findings


def _parse_depcheck(data: dict) -> list[dict]:
    findings = []
    for dep in data.get("dependencies", []):
        for vuln in dep.get("vulnerabilities", []):
            rule_id = vuln.get("name", "unknown")
            severity = vuln.get("severity", "medium").lower()
            message = vuln.get("description", "")[:200]
            file_path = dep.get("fileName", "")
            findings.append({
                "rule_id": rule_id,
                "tool": "DependencyCheck",
                "severity": severity,
                "message": message,
                "file_path": file_path,
                "line_number": None,
                "dedup_hash": _dedup_hash(rule_id, file_path, message),
            })
    return findings


def _sarif_level(level: str) -> str:
    return {"error": "high", "warning": "medium", "note": "low", "none": "info"}.get(level, "medium")


def _spotbugs_priority(priority: str) -> str:
    return {"1": "high", "2": "medium", "3": "low"}.get(priority, "low")
