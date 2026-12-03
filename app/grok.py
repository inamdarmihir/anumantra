"""Grok (xAI) integration: triage an issue and draft the petition email.

xAI exposes an OpenAI-compatible API. Without XAI_API_KEY we fall back to a simple
keyword heuristic and a fixed template so the app still works end to end offline.
"""
import json
import os

import httpx

CATEGORIES = ["air", "noise", "water", "sewage", "waste", "burning", "trees", "construction",
              "footpath", "road", "streetlight", "other"]

MIN_CONFIDENCE = 0.6  # below this, a human must confirm the category before anything is drafted

LEGAL_CONTEXT = """Relevant Indian law you may cite ONLY when it genuinely applies:
- Air (Prevention and Control of Pollution) Act, 1981
- Water (Prevention and Control of Pollution) Act, 1974
- Environment (Protection) Act, 1986
- Noise Pollution (Regulation and Control) Rules, 2000
- Solid Waste Management Rules, 2016 (burning of waste is prohibited)
- Maharashtra (Urban Areas) Protection and Preservation of Trees Act, 1975
- National Green Tribunal Act, 2010
Never invent section numbers, case names, or statistics. If unsure, cite the Act by name only."""

SYSTEM = f"""You help Pune citizens file accurate, polite, firm environmental petitions to civic authorities.
Return ONLY a JSON object. Be factual: use only what the citizen wrote. Do not accuse named individuals.
{LEGAL_CONTEXT}"""


def _keyword_triage(text: str) -> dict:
    t = text.lower()
    rules = [
        ("burning", ["burn", "smoke", "fire"]), ("sewage", ["sewage", "drain", "nala", "overflow"]),
        ("waste", ["garbage", "waste", "dump", "trash"]), ("noise", ["noise", "loud", "dj", "speaker"]),
        ("footpath", ["footpath", "pavement", "sidewalk"]), ("road", ["pothole", "road"]),
        ("streetlight", ["streetlight", "street light"]), ("trees", ["tree", "felling", "cutting"]), ("construction", ["construction", "dust", "debris"]),
        ("water", ["water", "river", "lake", "mula", "mutha"]), ("air", ["air", "pollution", "dust"]),
    ]
    category = next((c for c, kws in rules if any(k in t for k in kws)), "other")
    return {"category": category, "severity": 3, "summary": text[:200], "confidence": 0.3}


def _chat(messages: list[dict]) -> dict:
    key = os.environ.get("XAI_API_KEY")
    resp = httpx.post(
        "https://api.x.ai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": os.environ.get("XAI_MODEL", "grok-4"),
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def triage(title: str, description: str, area: str, image: tuple[str, str] | None = None) -> dict:
    """Classify the issue from text and, if given, a photo (mime, base64).

    Returns category, severity 1-5, summary and confidence 0-1. Without an API key the
    keyword fallback reports low confidence so a human confirms it.
    """
    text = f"{title}. {description}"
    if not os.environ.get("XAI_API_KEY"):
        return _keyword_triage(text)
    prompt = json.dumps({
        "task": "Classify this report. If a photo is attached, base the category on what it shows "
                "and say so in the summary. If the photo is not an environmental/civic issue, use 'other' "
                "with low confidence.",
        "categories": CATEGORIES,
        "title": title, "description": description, "area": area,
        "output": {"category": "one of categories", "severity": "1 (minor) to 5 (health emergency)",
                   "summary": "neutral 2-sentence summary", "confidence": "0.0 to 1.0, how sure you are"},
    })
    content: list[dict] = [{"type": "text", "text": prompt}]
    if image:
        content.append({"type": "image_url", "image_url": {"url": f"data:{image[0]};base64,{image[1]}"}})
    try:
        result = _chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}])
        if result.get("category") not in CATEGORIES:
            result["category"] = "other"
        result["severity"] = max(1, min(5, int(result.get("severity", 3))))
        result["confidence"] = max(0.0, min(1.0, float(result.get("confidence", 0.5))))
        return result
    except (httpx.HTTPError, ValueError, KeyError):
        return _keyword_triage(text)


def draft_petition(issue: dict, stage_parties: list[dict], prior_attempts: list[dict]) -> dict:
    """Draft subject + body for one escalation stage. Tone hardens as stages escalate."""
    addressee = ", ".join(f"{p['title']} ({p['name']})" for p in stage_parties)
    if not os.environ.get("XAI_API_KEY"):
        return _template(issue, addressee, prior_attempts)
    try:
        result = _chat([
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({
                "task": "Draft a petition email. Under 250 words, plain text, numbered requests, "
                        "ask for a written action-taken reply within 15 days. If prior_attempts is "
                        "non-empty, reference them with dates and escalate the tone (still courteous).",
                "issue": {k: issue[k] for k in ("title", "description", "area", "category", "severity", "summary")},
                "address_to": addressee,
                "prior_attempts": prior_attempts,
                "output": {"subject": "string", "body": "string, ends with 'Regards,' and nothing after"},
            })},
        ])
        return {"subject": result["subject"], "body": result["body"]}
    except (httpx.HTTPError, ValueError, KeyError):
        return _template(issue, addressee, prior_attempts)


def _template(issue: dict, addressee: str, prior: list[dict]) -> dict:
    follow = ""
    if prior:
        lines = "\n".join(f"- {p['sent_at'][:10]} to {p['to']}" for p in prior)
        follow = f"\nThis is a follow-up. Earlier petitions sent:\n{lines}\nNo satisfactory action-taken reply has been received.\n"
    return {
        "subject": f"[Petition] {issue['title']} - {issue['area']}, Pune",
        "body": (
            f"To: {addressee}\n\n"
            f"I am writing about an environmental issue in {issue['area']}, Pune.\n\n"
            f"{issue['summary'] or issue['description']}\n{follow}\n"
            "I request that you:\n1. Inspect the site and confirm in writing.\n"
            "2. Take corrective action under the applicable law.\n"
            "3. Send an action-taken reply within 15 days.\n\nRegards,"
        ),
    }
