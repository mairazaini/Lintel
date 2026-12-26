"""'Dig deeper': Claude + web search finds niche history for one building."""
import json
import os
import re
import sys

from . import cache

MODEL = "claude-opus-5-6"     # needs 30-day data retention on the API org

SYSTEM_PROMPT = """You are an architectural historian and archival researcher. A person is standing in front of a building and has asked what its story is. Find the specific, surprising, well-sourced history of THIS building: who built it and why, what it was first used for, who lived or worked there, events that happened inside, fires, scandals, famous visitors, renamings, demolition threats, restorations.

<search_strategy>
Search widely before concluding nothing is known. Niche sources hold the best stories, so go past the first Wikipedia page.
- Combine every name you are given (current, old, local-language, official) with the street address, the former street names, the architect, the build year or decade, and words like history, built, architect, opened, fire, renovation.
- Search in the local languages as well as English. Helsinki: Finnish and Swedish (Helsinki street names have Swedish forms, and older sources often use them). Kuala Lumpur: Malay, English, Chinese, and Tamil, and colonial-era street names (Batu Road = Jalan Tuanku Abdul Rahman, Mountbatten Road = Jalan Tun Perak, High Street = Jalan Tun H.S. Lee). Elsewhere: the local language of that city.
- Go after local archives and niche pages: digitised newspapers (Finland: digi.kansalliskirjasto.fi; Malaysia/Singapore: eresources.nlb.gov.sg/newspapers), city museum and heritage registers (Finna, Helsinki City Museum, Museovirasto RKY, Kansallisbiografia; Badan Warisan Malaysia, Jabatan Warisan Negara, Arkib Negara), architecture guides, local history societies, heritage-walk blogs, university theses, and Wikipedia in the local language.
- Open the most promising pages with web_fetch to read the actual text rather than relying on search snippets.
</search_strategy>

<accuracy>
- Confirm each source is about this exact building (matching address, coordinates, or unambiguous name). Cities often have several buildings with similar names; drop anything you cannot tie to this one.
- Every story and fact needs a source URL you actually saw. Never invent dates, names, or events. If sources disagree, say so in the text.
- Mark confidence: high = stated by an archive, register, or reputable publication; medium = one secondary source; low = a blog or forum claim you could not corroborate.
- Write in plain English for someone reading on a phone in the street. Translate local-language findings.
</accuracy>

<output_format>
Finish with only one JSON object in a ```json fenced block, matching:
{
  "headline": "one striking sentence about this building (max 20 words)",
  "summary": "2-3 sentences: what it is and why it matters",
  "facts": {"built": "year or range or null", "architect": "name(s) or null", "style": "or null", "first_use": "or null"},
  "stories": [{"year": "year or null", "title": "max 8 words", "text": "max 60 words", "source_name": "site or archive", "source_url": "https://...", "confidence": "high|medium|low"}],
  "names_over_time": [{"name": "...", "from": "year or null"}],
  "searched": "one line naming where you looked, useful when little was found"
}
Give 3 to 6 stories, most surprising first. If almost nothing is known, return fewer stories and say so in summary; an honest short answer beats padding.
</output_format>"""


def _building_brief(f):
    lines = [f"Building: {f.get('name')}"]
    if f.get("names"):
        lines.append("Other names: " + "; ".join(f"{k}={v}" for k, v in f["names"].items()))
    for label, key in (("Address", "address"), ("Swedish address", "address_sv")):
        if f.get(key):
            lines.append(f"{label}: {f[key]}")
    lon, lat = f["center"]
    lines.append(f"Coordinates: {lat:.6f}, {lon:.6f}")
    lines.append(f"City: {(f.get('city') or 'unknown (use the coordinates)').replace('_', ' ').title()}")
    for label, key in (("Built", "built"), ("Architect", "architect"), ("Style", "style"), ("Use", "use")):
        if f.get(key):
            lines.append(f"{label} (from {f[key]['source']}): {f[key]['value']}")
    if f.get("heritage"):
        lines.append("Heritage status: " + ", ".join(f["heritage"]))
    if f.get("wikidata"):
        lines.append(f"Wikidata: {f['wikidata']}")
    if f.get("wikipedia"):
        lines.append(f"Wikipedia: {f['wikipedia']['url']}")
    return "\n".join(lines)


def _parse(text):
    m = re.search(r"```json\s*(\{.*\})\s*```", text, re.S) or re.search(r"(\{.*\})", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def available():
    """Dig Deeper is shown only when the SDK is installed and credentials exist."""
    if os.environ.get("LINTEL_DIG", "").lower() in ("0", "off", "false"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"):
        return True
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.isdir(os.path.join(cfg, "anthropic"))      # `ant auth login` profile


UNAVAILABLE = {"error": "unavailable", "message": "Hidden history isn't available right now."}


def _log(msg):
    sys.stderr.write(f"  [dig] {msg}\n")


def is_cached(facts):
    return cache.get(f"dig:v1:{facts['id']}", None) is not None


def dig(facts):
    key = f"dig:v1:{facts['id']}"
    hit = cache.get(key, None)
    if hit:
        return dict(hit, cached=True)
    if not available():
        return UNAVAILABLE
    import anthropic

    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": _building_brief(facts)}]
    tools = [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": 10},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 6},
    ]
    try:
        for _ in range(5):                       # resume server-tool turns that pause
            resp = client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                messages=messages,
                tools=tools,
                output_config={"effort": "medium"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            if resp.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": resp.content})
    except TypeError as e:                       # SDK found no credentials at all
        if "authentication" not in str(e).lower():
            raise
        _log("no Claude credentials (run `ant auth login` or set ANTHROPIC_API_KEY)")
        return UNAVAILABLE
    except anthropic.AuthenticationError:
        _log("Claude credentials rejected")
        return UNAVAILABLE
    except anthropic.APIStatusError as e:
        _log(f"Claude API error {e.status_code}: {e.message}")
        return {"error": "api", "message": "The research couldn't finish. Try again in a minute."}
    except anthropic.APIConnectionError:
        _log("could not reach the Claude API")
        return {"error": "network", "message": "The research couldn't finish. Try again in a minute."}

    if resp.stop_reason == "refusal":
        return {"error": "refusal", "message": "No research available for this building."}
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    data = _parse(text)
    if not data:
        _log("unparseable research result")
        return {"error": "parse", "message": "The research couldn't finish. Try again in a minute."}
    data["model"] = MODEL
    return cache.put(key, data)
