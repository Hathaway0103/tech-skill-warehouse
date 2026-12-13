"""Draft the plan structure using declarative case fields."""
import re
from decimal import Decimal, DecimalException
def case_sections(case):
    """Consult case requirements without reading examples, sources or output schemas."""
    yield case
    for key in ("constraints", "requirements", "presentation", "report", "task", "input", "inputs", "briefing"):
        section = case.get(key)
        if isinstance(section, dict):
            yield section
def find(sections, keys):
    return next((section[key] for section in sections for key in keys
                 if key in section and section[key] is not None and section[key] != ""), None)
def whole_number(value, multiplier=1):
    if type(value) not in (int, float, str):
        return None
    try:
        parsed = Decimal(str(value)) * multiplier
    except DecimalException:
        return None
    if not parsed.is_finite() or not 0 <= parsed <= 2**31 - 1 or parsed != parsed.to_integral_value():
        return None
    return int(parsed)
def duration(sections):
    for keys, multiplier in (
        (("duration_seconds", "time_seconds", "total_seconds"), 1),
        (("duration_minutes", "time_minutes"), 60),
    ):
        value = find(sections, keys)
        if value is not None:
            return whole_number(value, multiplier)
    value = find(sections, ("duration", "time_limit"))
    if isinstance(value, str):
        found = re.fullmatch(
            r"\s*(\d+(?:\.\d+)?)\s*(秒|s|sec(?:ond)?s?|分钟|分|min(?:ute)?s?)\s*",
            value, re.IGNORECASE,
        )
        if found:
            number, unit = found.groups()
            return whole_number(number, 1 if unit.lower().startswith(("秒", "s")) else 60)
    return None
def scaffold(case, case_path):
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("case.json requires the original case_id")
    sections = list(case_sections(case))
    design = {}
    for field, keys in (
        ("template", ("template", "template_file", "template_pptx")),
        ("starting_deck", ("starting_deck", "starting_pptx", "source_deck")),
    ):
        raw = find(sections, keys)
        if isinstance(raw, dict):
            raw = raw.get("path")
        if isinstance(raw, str) and raw.strip():
            design[field] = str((case_path.resolve().parent / raw.strip()).resolve())
    notes = []
    if len(design) == 2:
        notes.append("Choose one starting point after reading the task. Template and starting deck: "
                     + ", ".join(design.values()))
        design.clear()
    count = whole_number(find(sections, ("slide_count", "page_count", "slides", "pages")))
    if not count or count > 500:
        notes.append("Set slide_count from the task and add one slide record per page.")
        count = None
    audience = find(sections, ("audience", "target_audience", "listeners"))
    total = duration(sections)
    if not total:
        notes.append("Set briefing.duration_seconds from the task; use explicit units.")
    must_cover = find(sections, ("must_cover", "required_topics", "required_content"))
    if isinstance(must_cover, str):
        must_cover = [must_cover]
    has_qa = find(sections, ("qa_inside_seconds",))
    reserve = find(sections, ("reserve_seconds",))
    return {
        "case_id": case["case_id"],
        "audience": audience if isinstance(audience, str) else "",
        "slide_count": count,
        **design,
        "must_cover": must_cover if isinstance(must_cover, list) else [],
        "briefing": {
            "goal": "", "prior_knowledge": "", "priority": "",
            "duration_seconds": total,
            "qa_inside_seconds": whole_number(has_qa) if has_qa is not None else 0,
            "reserve_seconds": whole_number(reserve) if reserve is not None else 0,
            "decisions": [], "questions": [],
        },
        "sources": {},
        "slides": [
            {
                "role": "", "claim": "", "refs": [], "notes": "", "objects": [], "layout": None,
                "delivery": {"seconds": None, "strength": "", "scope": ""},
            }
            for _ in range(count or 0)
        ],
    }, notes
