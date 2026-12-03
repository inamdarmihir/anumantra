"""Accountability directory: who is responsible for an issue, from ward level up."""
import csv
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# Escalation order of authority levels, closest to the problem first.
LEVEL_ORDER = ["ward", "corporator", "department", "regulator", "executive", "legal"]


def _read(name: str) -> list[dict]:
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache
def authorities() -> list[dict]:
    return _read("authorities.csv")


@lru_cache
def wards() -> list[dict]:
    return _read("wards.csv")


@lru_cache
def corporators() -> list[dict]:
    return _read("corporators.csv")


@lru_cache
def channels() -> list[dict]:
    return _read("channels.csv")


def channels_for(authority_id: str) -> list[dict]:
    out = []
    for c in channels():
        if c["authority_id"] != authority_id:
            continue
        out.append({**c, "accepts_photo": c["accepts_photo"] == "true", "verified": c["verified"] == "true"})
    return out


def reload() -> None:
    channels.cache_clear()
    authorities.cache_clear()
    wards.cache_clear()
    corporators.cache_clear()


def find_ward(area: str) -> dict | None:
    needle = area.strip().lower()
    for ward in wards():
        if any(a.lower() in needle or needle in a.lower() for a in ward["areas"].split("|") if a):
            return ward
    return None


def build_chain(area: str, category: str) -> tuple[str | None, list[dict]]:
    """Return (ward_office, ordered list of responsible parties) for an issue."""
    ward = find_ward(area)
    chain: list[dict] = []
    if ward:
        chain.append({
            "level": "ward",
            "name": f"Ward Office: {ward['ward_name']}",
            "title": "Assistant Municipal Commissioner / Ward Officer",
            "department": "PMC",
            "email": ward["ward_officer_email"],
            "verified": ward["verified"] == "true",
            "source_url": ward["corporators_source"],
        })
        for c in corporators():
            if c["ward_office"] == ward["ward_office"]:
                chain.append({
                    "level": "corporator",
                    "name": c["name"],
                    "title": f"Corporator, Prabhag {c['prabhag']}",
                    "department": c["party"],
                    "email": c["email"],
                    "verified": c["verified"] == "true",
                    "source_url": c["source_url"],
                })
    for a in authorities():
        topics = a["topics"].split("|")
        if category in topics or (a["level"] in ("executive", "legal") and "all" in topics):
            chain.append({
                "id": a["id"],
                "channels": channels_for(a["id"]),
                "level": a["level"],
                "name": a["name"],
                "title": a["title"],
                "department": a["department"],
                "email": a["email"],
                "verified": a["verified"] == "true",
                "source_url": a["source_url"],
            })
    chain.sort(key=lambda p: LEVEL_ORDER.index(p["level"]))
    return (ward["ward_office"] if ward else None), chain


def group_by_stage(chain: list[dict]) -> list[list[dict]]:
    """Escalation stages: each stage is one level of authority."""
    stages: list[list[dict]] = []
    for party in chain:
        if stages and stages[-1][0]["level"] == party["level"]:
            stages[-1].append(party)
        else:
            stages.append([party])
    return stages
