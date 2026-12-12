"""Check timed slide plans and write a speaker guide from the same notes as the PPTX."""
import math
import re


PAGE_TYPES = {"content", "cover", "agenda", "divider"}


def page_type(page):
    value = page.get("page_type", "content")
    if value not in PAGE_TYPES:
        raise ValueError(f"unknown page_type: {value}")
    return value


def required_text(record, key, location):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location}.{key}: expected nonempty text")
    return value.strip()


def seconds(record, key, location, default=None):
    value = record.get(key, default)
    if type(value) is not int or value < 0:
        raise ValueError(f"{location}.{key}: expected nonnegative integer seconds")
    return value


def references(record, sources, location, default=None):
    refs = record.get("refs", default)
    if not isinstance(refs, list) or not refs or any(
        not isinstance(ref, str) or ref not in sources for ref in refs
    ):
        raise ValueError(f"{location}.refs: expected known source IDs")
    return list(dict.fromkeys(refs))


def speech_seconds(text, han_per_minute, words_per_minute):
    han_pattern = r"[\u3400-\u9fff\U00020000-\U000323af]"
    han_count = len(re.findall(han_pattern, text))
    other = re.sub(han_pattern, " ", text)
    words = re.findall(r"[^\W_]+(?:[-'’.][^\W_]+)*", other)
    return math.ceil(60 * (han_count / han_per_minute + len(words) / words_per_minute))


def audit(plan):
    briefing = plan["briefing"]
    goal = required_text(briefing, "goal", "briefing")
    prior_knowledge = required_text(briefing, "prior_knowledge", "briefing")
    priority = required_text(briefing, "priority", "briefing")
    audience = required_text(plan, "audience", "plan")
    total = seconds(briefing, "duration_seconds", "briefing")
    questions_seconds = seconds(briefing, "qa_inside_seconds", "briefing", 0)
    reserve = seconds(briefing, "reserve_seconds", "briefing", 0)
    han_per_minute = seconds(briefing, "han_per_minute", "briefing", 220)
    words_per_minute = seconds(briefing, "words_per_minute", "briefing", 130)
    if min(total, han_per_minute, words_per_minute) <= 0 or questions_seconds + reserve >= total:
        raise ValueError("briefing: invalid duration, reserved time or speech rate")

    sources = plan["sources"]
    elapsed, pages, warnings = 0, [], []
    for number, slide in enumerate(plan["slides"], 1):
        location = f"slide {number}.delivery"
        delivery = slide["delivery"]
        layout_role = page_type(slide)
        claim = slide.get("claim")
        needs_evidence = layout_role == "content" or bool(claim)
        kind = delivery.get("kind", "spoken")
        allocated = seconds(delivery, "seconds", location)
        visual = seconds(delivery, "visual_seconds", location, 0)
        if kind not in {"spoken", "backup", "silent"} or (kind == "spoken") != (allocated > 0):
            raise ValueError(f"{location}: spoken slides need time and other slides need 0 seconds")
        if visual > allocated:
            raise ValueError(f"{location}: visual time exceeds the slide budget")
        note = (required_text(slide, "notes", f"slide {number}")
                if kind == "spoken" or needs_evidence else slide.get("notes", "").strip())
        transition = delivery.get("transition", "").strip()
        spoken = "\n\n".join(part for part in (note, transition) if part)
        if kind == "spoken":
            estimate = speech_seconds(spoken, han_per_minute, words_per_minute) + visual
            measured = delivery.get("rehearsed_seconds")
            if measured is not None:
                measured = seconds(delivery, "rehearsed_seconds", location)
                if measured <= 0:
                    raise ValueError(f"{location}: rehearsal time must be positive")
            expected = measured if measured is not None else estimate
            if expected > allocated:
                basis = "rehearsal" if measured is not None else "estimate"
                warnings.append(f"第 {number} 页 {basis} 超出预算 {expected - allocated} 秒")
            start, end = elapsed, elapsed + allocated
        else:
            start = end = estimate = measured = None
        pages.append({
            "page": number, "kind": kind, "page_type": layout_role, "role": slide["role"],
            "claim": required_text(slide, "claim", f"slide {number}") if needs_evidence else None,
            "strength": required_text(delivery, "strength", location) if needs_evidence else None,
            "scope": required_text(delivery, "scope", location) if needs_evidence else None,
            "start_seconds": start, "end_seconds": end, "allocated_seconds": allocated,
            "visual_seconds": visual, "estimated_seconds": estimate, "rehearsed_seconds": measured,
            "notes": note, "transition": transition, "spoken_text": spoken,
            "refs": references(slide, sources, f"slide {number}") if needs_evidence or slide.get("refs") else [],
        })
        elapsed += allocated
    remaining = total - questions_seconds - reserve - elapsed
    if not elapsed or remaining < 0:
        raise ValueError(f"briefing: planned talk {elapsed}s exceeds or lacks a speaking budget "
                         f"({total - questions_seconds - reserve}s available)")

    destinations = {"main": {"spoken", "silent"}, "backup": {"backup"}, "notes": {"spoken", "backup"}}
    decisions = []
    for number, item in enumerate(briefing.get("decisions", []), 1):
        location = f"briefing.decisions[{number}]"
        placement = item["placement"]
        page = item.get("page")
        if placement not in {*destinations, "omit"}:
            raise ValueError(f"{location}: invalid placement {placement}")
        if placement != "omit" and (
            type(page) is not int or not 1 <= page <= len(pages)
            or pages[page - 1]["kind"] not in destinations[placement]
        ):
            raise ValueError(f"{location}: destination does not match page {page}")
        if placement == "omit" and page is not None:
            raise ValueError(f"{location}: omitted content cannot have a destination page")
        decisions.append({
            "content": required_text(item, "content", location),
            "reason": required_text(item, "reason", location),
            "placement": placement, "page": page, "refs": references(item, sources, location),
        })

    questions = []
    for number, item in enumerate(briefing.get("questions", []), 1):
        location = f"briefing.questions[{number}]"
        linked = item.get("pages", [])
        if not isinstance(linked, list) or any(type(n) is not int or not 1 <= n <= len(pages) for n in linked):
            raise ValueError(f"{location}: invalid page references")
        questions.append({
            "question": required_text(item, "question", location),
            "answer": required_text(item, "answer", location),
            "scope": required_text(item, "scope", location),
            "pages": list(dict.fromkeys(linked)), "refs": references(item, sources, location),
        })
    return {
        "case_id": plan["case_id"], "audience": audience, "goal": goal,
        "prior_knowledge": prior_knowledge, "priority": priority,
        "duration_seconds": total, "spoken_seconds": elapsed, "qa_inside_seconds": questions_seconds,
        "reserve_seconds": reserve, "remaining_seconds": remaining, "warnings": warnings,
        "estimate_rates": {"han_per_minute": han_per_minute, "words_per_minute": words_per_minute},
        "pages": pages, "decisions": decisions, "questions": questions,
    }


def speaker_guide(record, sources):
    def citations(refs):
        return "；".join(f"{sources[ref]['file']} · {sources[ref]['locator']}" for ref in refs)

    def clock(value):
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
        lines.extend(["", f"## 第 {page['page']} 页 · {time} · {page['role']}", ""])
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
    for item in record["questions"]:
        page_text = "、".join(str(n) for n in item["pages"])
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
