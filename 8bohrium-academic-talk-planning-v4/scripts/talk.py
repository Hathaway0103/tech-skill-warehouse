"""Check timed slide plans and write a speaker guide from the same notes as the PPTX."""
import math
import re


PAGE_TYPES = {"content", "cover", "agenda", "divider"}


class Problems(list):
    """Validation messages gathered in a single pass.

    The earlier checker stopped at the first fault, so a twelve page skeleton needed one
    build cycle per missing field.  Every reader below appends a message and returns a
    usable default instead, which lets one run report the whole list at once.
    """

    def add(self, message):
        self.append(message)


def page_type(page):
    value = page.get("page_type", "content")
    if not isinstance(value, str) or value not in PAGE_TYPES:
        raise ValueError(f"unknown page_type: {value}")
    return value


def raw_text(value):
    return value.strip() if isinstance(value, str) else ""


def text_of(record, key, location, problems, default=""):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.add(f"{location}.{key}: expected nonempty text")
        return default
    return value.strip()


def seconds_of(record, key, location, problems, default=None):
    value = record.get(key, default)
    if type(value) is not int or value < 0:
        problems.add(f"{location}.{key}: expected nonnegative integer seconds")
        return 0 if default is None else default
    return value


def refs_of(record, sources, location, problems, default=None):
    refs = record.get("refs", default)
    if not isinstance(refs, list) or not refs or any(
        not isinstance(ref, str) or ref not in sources for ref in refs
    ):
        problems.add(f"{location}.refs: expected known source IDs")
        return []
    return list(dict.fromkeys(refs))


def speech_seconds(text, han_per_minute, words_per_minute):
    han_pattern = r"[\u3400-\u9fff\U00020000-\U000323af]"
    han_count = len(re.findall(han_pattern, text))
    other = re.sub(han_pattern, " ", text)
    words = re.findall(r"[^\W_]+(?:[-'’.][^\W_]+)*", other)
    return math.ceil(60 * (han_count / han_per_minute + len(words) / words_per_minute))


def audit(plan):
    """Return ``(record, problems)``; the record stays usable even when problems exist."""
    problems = Problems()
    briefing = plan.get("briefing")
    if not isinstance(briefing, dict):
        problems.add("briefing: expected an object with goal, prior_knowledge, priority, duration_seconds")
        briefing = {}
    goal = text_of(briefing, "goal", "briefing", problems)
    prior_knowledge = text_of(briefing, "prior_knowledge", "briefing", problems)
    priority = text_of(briefing, "priority", "briefing", problems)
    audience = text_of(plan, "audience", "plan", problems)
    total = seconds_of(briefing, "duration_seconds", "briefing", problems)
    questions_seconds = seconds_of(briefing, "qa_inside_seconds", "briefing", problems, 0)
    reserve = seconds_of(briefing, "reserve_seconds", "briefing", problems, 0)
    han_per_minute = seconds_of(briefing, "han_per_minute", "briefing", problems, 220)
    words_per_minute = seconds_of(briefing, "words_per_minute", "briefing", problems, 130)
    rates = (han_per_minute, words_per_minute)
    if min(total, *rates) <= 0 or questions_seconds + reserve >= total:
        problems.add("briefing: invalid duration, reserved time or speech rate")
        han_per_minute, words_per_minute = 220, 130
        if total <= 0:
            total = 1
        if questions_seconds + reserve >= total:
            questions_seconds, reserve = 0, 0

    sources = plan.get("sources")
    if not isinstance(sources, dict):
        problems.add("sources: expected an object keyed by source ID")
        sources = {}
    slides = plan.get("slides")
    if not isinstance(slides, list):
        problems.add("slides: expected a list of pages")
        slides = []
    elapsed, pages, warnings = 0, [], []
    for number, slide in enumerate(slides, 1):
        location = f"slide {number}.delivery"
        if not isinstance(slide, dict):
            problems.add(f"slide {number}: expected an object")
            slide = {}
        delivery = slide.get("delivery")
        if not isinstance(delivery, dict):
            problems.add(f"slide {number}.delivery: expected an object with seconds and kind")
            delivery = {}
        try:
            layout_role = page_type(slide)
        except ValueError as exc:
            problems.add(f"slide {number}: {exc}")
            layout_role = "content"
        claim = slide.get("claim")
        needs_evidence = layout_role == "content" or bool(claim)
        kind = delivery.get("kind", "spoken")
        allocated = seconds_of(delivery, "seconds", location, problems)
        visual = seconds_of(delivery, "visual_seconds", location, problems, 0)
        if not isinstance(kind, str) or kind not in ("spoken", "backup", "silent") or (kind == "spoken") != (allocated > 0):
            problems.add(f"{location}: spoken slides need time and other slides need 0 seconds")
            if kind not in ("spoken", "backup", "silent"):
                kind = "silent"
            elif kind == "spoken":
                kind = "silent"
        if visual > allocated:
            problems.add(f"{location}: visual time exceeds the slide budget")
            visual = allocated
        note = (text_of(slide, "notes", f"slide {number}", problems)
                if kind == "spoken" or needs_evidence else raw_text(slide.get("notes")))
        transition = raw_text(delivery.get("transition"))
        spoken = "\n\n".join(part for part in (note, transition) if part)
        estimate = measured = None
        if kind == "spoken":
            estimate = speech_seconds(spoken, han_per_minute, words_per_minute) + visual
            measured = delivery.get("rehearsed_seconds")
            if measured is not None:
                measured = seconds_of(delivery, "rehearsed_seconds", location, problems)
                if measured <= 0:
                    problems.add(f"{location}: rehearsal time must be positive")
                    measured = None
            expected = measured if measured is not None else estimate
            if expected > allocated:
                basis = "rehearsal" if measured is not None else "estimate"
                warnings.append(f"第 {number} 页 {basis} 超出预算 {expected - allocated} 秒")
            start, end = elapsed, elapsed + allocated
        else:
            start = end = None
        pages.append({
            "page": number, "kind": kind, "page_type": layout_role, "role": raw_text(slide.get("role")),
            "claim": text_of(slide, "claim", f"slide {number}", problems) if needs_evidence else None,
            "strength": text_of(delivery, "strength", location, problems) if needs_evidence else None,
            "scope": text_of(delivery, "scope", location, problems) if needs_evidence else None,
            "start_seconds": start, "end_seconds": end, "allocated_seconds": allocated,
            "visual_seconds": visual, "estimated_seconds": estimate, "rehearsed_seconds": measured,
            "notes": note, "transition": transition, "spoken_text": spoken,
            "refs": refs_of(slide, sources, f"slide {number}", problems)
            if needs_evidence or slide.get("refs") else [],
        })
        elapsed += allocated
    remaining = total - questions_seconds - reserve - elapsed
    if not elapsed:
        problems.add("briefing: no page carries a speaking budget")
    elif remaining < 0:
        problems.add(f"briefing: planned talk {elapsed}s exceeds the "
                     f"{total - questions_seconds - reserve}s available")

    destinations = {"main": {"spoken", "silent"}, "backup": {"backup"}, "notes": {"spoken", "backup"}}
    decisions = []
    raw_decisions = briefing.get("decisions") or []
    if not isinstance(raw_decisions, list):
        problems.add("briefing.decisions: expected a list")
        raw_decisions = []
    for number, item in enumerate(raw_decisions, 1):
        location = f"briefing.decisions[{number}]"
        if not isinstance(item, dict):
            problems.add(f"{location}: expected an object")
            item = {}
        placement = item.get("placement")
        page_number = item.get("page")
        if placement not in (*destinations, "omit"):
            problems.add(f"{location}: invalid placement {placement}")
            placement, page_number = "omit", None
        elif placement != "omit" and (
            type(page_number) is not int or not 1 <= page_number <= len(pages)
            or pages[page_number - 1]["kind"] not in destinations[placement]
        ):
            problems.add(f"{location}: destination does not match page {page_number}")
            page_number = None
        elif placement == "omit" and page_number is not None:
            problems.add(f"{location}: omitted content cannot have a destination page")
            page_number = None
        decisions.append({
            "content": text_of(item, "content", location, problems),
            "reason": text_of(item, "reason", location, problems),
            "placement": placement, "page": page_number,
            "refs": refs_of(item, sources, location, problems),
        })

    questions = []
    raw_questions = briefing.get("questions") or []
    if not isinstance(raw_questions, list):
        problems.add("briefing.questions: expected a list")
        raw_questions = []
    for number, item in enumerate(raw_questions, 1):
        location = f"briefing.questions[{number}]"
        if not isinstance(item, dict):
            problems.add(f"{location}: expected an object")
            item = {}
        linked = item.get("pages") or []
        if not isinstance(linked, list) or any(
            type(n) is not int or not 1 <= n <= len(pages) for n in linked
        ):
            problems.add(f"{location}: invalid page references")
            linked = [n for n in linked if type(n) is int and 1 <= n <= len(pages)] if isinstance(linked, list) else []
        questions.append({
            "question": text_of(item, "question", location, problems),
            "answer": text_of(item, "answer", location, problems),
            "scope": text_of(item, "scope", location, problems),
            "pages": list(dict.fromkeys(linked)),
            "refs": refs_of(item, sources, location, problems),
        })
    record = {
        "case_id": plan.get("case_id"), "audience": audience, "goal": goal,
        "prior_knowledge": prior_knowledge, "priority": priority,
        "duration_seconds": total, "spoken_seconds": elapsed, "qa_inside_seconds": questions_seconds,
        "reserve_seconds": reserve, "remaining_seconds": remaining, "warnings": warnings,
        "estimate_rates": {"han_per_minute": han_per_minute, "words_per_minute": words_per_minute},
        "pages": pages, "decisions": decisions, "questions": questions,
    }
    return record, list(problems)


def speaker_guide(record, sources):
    def citations(refs):
        return "；".join(f"{sources[ref]['file']} · {sources[ref].get('locator') or '定位待补'}"
                        if ref in sources else f"{ref}（来源待核）" for ref in refs)

    def clock(value):
        if not isinstance(value, int):
            return "未安排"
        minute, second = divmod(value, 60)
        return f"{minute}:{second:02d}"

    lines = [
        "# 学术汇报讲者手册", "", f"**听众**　{record['audience']}",
        f"**目标**　{record['goal']}", f"**先验知识**　{record['prior_knowledge']}",
        f"**关注点**　{record['priority']}", "",
        f"讲述 {record['spoken_seconds']} 秒，计入总时限的问答 {record['qa_inside_seconds']} 秒，"
        f"预留 {record['reserve_seconds']} 秒，余量 {record['remaining_seconds']} 秒。", "",
    ]
    lines.extend(f"- {warning}" for warning in record["warnings"])
    labels = {"backup": "备答", "silent": "不计口述"}
    for page in record["pages"]:
        time = labels.get(page["kind"])
        if time is None:
            time = f"{clock(page['start_seconds'])}–{clock(page['end_seconds'])}"
        slide_number = page.get("deck_slide", page["page"])
        heading = (f"第 {slide_number} 页（计划第 {page['page']} 页）" if slide_number != page["page"]
                   else f"第 {slide_number} 页")
        if slide_number is None:
            heading = f"计划第 {page['page']} 页（成稿待补）"
        lines.extend(["", f"## {heading} · {time} · {page['role']}", ""])
        if page["claim"]:
            lines.extend([f"**主张**　{page['claim']}", f"**证据强度与范围**　{page['strength']}。{page['scope']}", ""])
        if page["spoken_text"]:
            lines.extend([page["spoken_text"], ""])
        if page["refs"]:
            lines.append(f"**材料定位**　{citations(page['refs'])}")
        for check in page.get("numeric_checks", []):
            if check["status"] in {"review", "mismatch", "invalid_binding"}:
                excerpt = check.get("span") or check.get("context")
                lines.append(f"- **数值复核**　{check['field']} · {excerpt}（{check['status']}）")
    if record["questions"]:
        lines.extend(["", "## 现场问答"])
    deck_pages = {p["page"]: p.get("deck_slide", p["page"]) for p in record["pages"]}
    for item in record["questions"]:
        page_text = "、".join(str(deck_pages[n]) if deck_pages.get(n) is not None
                             else f"计划第 {n} 页待补" for n in item["pages"])
        lines.extend(["", f"**{item['question']}**", "", item["answer"], "", f"**适用范围**　{item['scope']}"])
        if page_text:
            lines.append(f"**可回看的页码**　{page_text}")
        lines.append(f"**材料定位**　{citations(item['refs'])}")
    if record["decisions"]:
        labels = {"main": "主线", "backup": "备答", "notes": "备注", "omit": "省略"}
        lines.extend(["", "## 内容取舍", ""])
        for item in record["decisions"]:
            destination = labels[item["placement"]]
            if item["page"] is not None:
                destination += f"第 {item['page']} 页"
            lines.append(f"- **{item['content']} → {destination}**。{item['reason']}。{citations(item['refs'])}")
    return "\n".join(lines) + "\n"
