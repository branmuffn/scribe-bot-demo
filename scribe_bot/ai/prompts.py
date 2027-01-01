"""Prompts and output validation for meeting extraction (OUTPUT_DESIGN.md v1).

EXTRACT_V2 is the prompt Brian rated 28/28 on recording #3 (benchmarks/llm_bench.py); keep wording changes rare and
re-score the benchmark set after any change. v2.1 (2026-10-19) adds only a topic title; the v2 text is unchanged.
v2.2 (2026-10-20) adds only area + area_confidence (auto-file). Not re-scored, by Brian's DECISION: his older-recording
tests after the rev 2 deploy are the check; revert this if those pages are worse.
v2.3 (2026-12-23, Brian's yes after 16 talks were checked against their transcripts) adds two rules: only real promises are
tasks, and one item per action with the latest details. Checked on 8 of those talks, before and after.
Glossary fixes are applied in code, never by the AI.
"""
from __future__ import annotations

import json
import re

EXTRACT_V2 = """You turn a meeting transcript into notes for {me}. Each line is "[number] Speaker: text".
Work through the whole transcript from first line to last. For every line, ask:
1. Does it settle or agree something? -> decisions
2. Does {me} say he will do something? -> tasks (owner is always {me})
3. Does someone else say they will do something for {me} or for the group? -> waiting_on (owner = that person)
4. Does it reveal a fact about a person or organization (job, school, location, history, role, plans)? -> people_facts
Rules:
- Who a fact is about: when a speaker says "I ...", the fact is about THAT speaker, not about {me}. Check the speaker name on the line.
- Owner: "I'll send it" said by Alex means owner Alex. Never move another person's commitment into {me}'s tasks.
- Skip things that were completed during the meeting (e.g. "I just emailed you the file").
- Only a real promise to {me} or to this group is a task or waiting_on item. An offer to a whole room, advice or instructions
  to an audience, someone's own private plans and news (about other people, or work already under way) are not, and they are
  not decisions either.
- One item per action. Before answering, merge items about the same action, in tasks and waiting_on together. Then check each
  one against the lines after it: if it was done, arranged or dropped by the end, leave it out; if it changed (a new date),
  use the latest. The summary and decisions use the latest too: something settled later is not "to be confirmed".
- due: copy the time phrase exactly as said ("before November 15th", "later next week"), or null. Never invent a date.
- Be thorough: a real item with lower confidence is better than a missing item. A 30-minute 1:1 usually has several of each.
- summary: 3 to 6 sentences, naming who will do what.
- line: the transcript line number where it was said."""

PROMPT_VERSION = "v2.3"
TITLE_RULE = ("\n- title: 3 to 8 words saying what the conversation was about (its topic). No date, and no names unless "
              "the topic needs them.")
TITLE_MAX = 80
# One AI run per talk (Brian, 2026-11-22): the list names come in the same reply (no separate short-name send), and so
# do detailed notes for talks of 30 minutes or more.
SHORT_RULE = ('\n- short_title: 2 to 4 words naming the topic for a phone list, e.g. "Budget review". No date.'
              '\n- in each task and waiting_on item, "short": at most 6 words, starting with the action, keeping the key '
              'person or thing, no due date.')
SHORT_MAX, TASK_SHORT_MAX = 40, 60
DETAIL_RULE = ('\n- detailed: detailed notes as one string. Group them by topic in the order they came up: a line '
               '"## <short topic name>" then 3 to 8 lines starting with "- " covering what was said, reasons, numbers, '
               'names, dates, open questions and anything agreed. End with "## Next steps" (who does what, by when) if '
               'there are any.')
DETAIL_MIN_S = 30 * 60
AREA_RULE = ('\n- area: "work" if this conversation is mainly about {me}\'s job, "school" if it is about his classes or '
             'studies, "personal" if it is about his personal life (family, friends, health, home, hobbies), "other" if '
             "none of these fit; area_confidence: 0 to 1, how sure you are.")   # school/other: Brian, 2026-11-21

SPEAKER_NOTE = ("\nSpeaker labels come from automatic speaker separation and may be wrong or split one person "
                "into several labels; use context.\nOutput ONLY one JSON object with this shape, no prose:\n")

SCHEMA_TEXT = ('{"title": str, "area": "work"|"school"|"personal"|"other", "area_confidence": number, "summary": str,"decisions": [{"text": str, "line": int}], '
               '"tasks": [{"title": str, "owner": str, "due": str|null, "confidence": number, "line": int}], '
               '"waiting_on": [{"title": str, "owner": str, "due": str|null, "confidence": number, "line": int}], '
               '"people_facts": [{"person": str, "fact": str, "line": int}]}')

FACT_TYPES = ("birthday", "family", "event", "preference", "work", "other")

# F6: one template per meeting type, added after the v2 rules. 1:1 stays empty so the rated v2 prompt is unchanged.
# Brian can edit each in Settings → Summary templates (setting "template:<type>"); {me} becomes his name.
# Brian, 2026-11-20: only four types (Intro and Voice note removed; a one-voice recording is Personal).
MEETING_TYPES = {"1:1": "1:1", "multi": "Group", "learning": "Learning", "personal": "Personal"}
TEMPLATES = {
    "1:1": "",
    "multi": ("This is a group meeting. summary: one sentence on the purpose, then one short paragraph per main topic, "
              "each starting with the topic name and a colon, separated by a blank line. Name who owns each next step."),
    "personal": ("This is a personal conversation, not a work meeting. summary: warm, plain language about what was talked "
                 "about and any plans; no business words like \"action items\". tasks only for real promises. people_facts "
                 "matter most: family, birthdays, events, preferences. If only {me} speaks (a note to himself), keep the summary to 1 "
                 "to 3 sentences and list what he says he needs to do as tasks."),
    "learning": ("This is a talk, class, sermon, training or podcast {me} is learning from, not a meeting. summary: one "
                 "sentence on the topic and who is teaching, then the key ideas as short paragraphs, each starting with "
                 "the idea's name and a colon, separated by a blank line; include examples or quotes worth remembering. "
                 "tasks: only things {me} himself says he will do, usually none; never turn advice to the audience into "
                 "tasks. decisions and waiting_on: usually empty. people_facts: only about people {me} knows personally."),
}


# The type wasn't picked by Brian: let the same AI call notice a talk/class and switch to the Learning rules
# (about 150 more input tokens, ~$0.0005; no second run). Brian's own pick is never overridden.
LEARNING_DETECT = ('\n- If this is clearly not a meeting but a talk, class, sermon, training or podcast {me} is listening to, '
                   'set "learning": true and follow these rules instead of the meeting type above (else false): {rules}')


TAG_RULE = ('\n- tags: up to 3 of these existing tags that clearly fit, else []. Use them exactly as written and never '
            'make up a new one: {tags}. Add it to the JSON as "tags": [str].')


def extract_system(me: str = "Brian", meeting_type: str | None = None, template: str | None = None,
                   detect_learning: bool = False, tags: list[str] | None = None, detailed: bool = False) -> str:
    """The v2 prompt, plus the meeting type's template when it has one (custom text from Settings, else the default)."""
    text = (template if template is not None else TEMPLATES.get(meeting_type or "", "")).strip()
    extra = f"\nMeeting type: {MEETING_TYPES.get(meeting_type, meeting_type)}. {text.replace('{me}', me)}" if text else ""
    if detect_learning and meeting_type != "learning":
        extra += LEARNING_DETECT.format(me=me, rules=TEMPLATES["learning"].split(", not a meeting. ", 1)[1].replace("{me}", me))
    tag_rule = TAG_RULE.format(tags=json.dumps(tags[:200])) if tags else ""   # M4: the AI only picks existing tags
    schema = SCHEMA_TEXT.replace('"summary": str,', '"short_title": str, "summary": str,' + (' "detailed": str,' if detailed else ''))
    schema = schema.replace('"title": str, "owner": str,', '"title": str, "short": str, "owner": str,')
    if detect_learning and meeting_type != "learning":   # in the shape too: Haiku followed the rules but left the mark out
        schema = schema.replace('{"title": str, "area"', '{"learning": bool, "title": str, "area"', 1)
    return (EXTRACT_V2.format(me=me) + extra + TITLE_RULE + SHORT_RULE + (DETAIL_RULE if detailed else "")
            + AREA_RULE.format(me=me) + tag_rule + SPEAKER_NOTE + schema)


_SPACED = r"0-9A-Za-z_\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF"   # letters of scripts that put spaces between words


def apply_glossary(text: str, fixes: dict[str, str]) -> str:
    """Known mishearing -> correct term, case-insensitive, whole words only (L1: "ian" > "Iain" made "Brian" "BrIain").
    Chinese and other text without spaces has no word edges to look for, so there a term matches anywhere."""
    for wrong, right in fixes.items():
        if not wrong:
            continue
        left = rf"(?<![{_SPACED}])" if re.match(f"[{_SPACED}]", wrong) else ""
        end = rf"(?![{_SPACED}])" if re.match(f"[{_SPACED}]", wrong[-1]) else ""
        text = re.sub(left + re.escape(wrong) + end, lambda m: right, text, flags=re.IGNORECASE)
    return text


def render(lines: list[tuple[int, str, str]]) -> str:
    """(line number, speaker name, text) -> the "[n] Name: text" transcript the prompt expects."""
    return "\n".join(f"[{i}] {name}: {text}" for i, name, text in lines)


class InvalidOutput(ValueError):
    pass


def _items(data: dict, key: str, fields: dict[str, tuple], forgiving: bool = False) -> list[dict]:
    """forgiving: leave out an item with a fault instead of refusing the whole answer."""
    rows = data.get(key)
    if not isinstance(rows, list):
        raise InvalidOutput(f"{key} is not a list")
    out = []
    for r in rows:
        if forgiving:
            try:
                out += _items({key: [r]}, key, fields)
            except InvalidOutput:
                pass
            continue
        if not isinstance(r, dict):
            raise InvalidOutput(f"{key} item is not an object")
        for f, types in fields.items():
            if f in r and r[f] is not None and not isinstance(r[f], types):
                raise InvalidOutput(f"{key}.{f} has the wrong type")
        required = [f for f in fields if f not in ("due", "confidence", "line")]
        if any(not r.get(f) for f in required):
            raise InvalidOutput(f"{key} item missing {required}")
        out.append(r)
    return out


def clean_title(value) -> str | None:
    """The AI's topic title, tidied; None if missing or unusable (the conversation keeps its fallback title)."""
    if not isinstance(value, str):
        return None
    title = re.sub(r"\s+", " ", value).strip().strip("\"'“”‘’").strip().rstrip(".")
    return title[:TITLE_MAX].rstrip() or None


def parse_extract(text: str, forgiving: bool = False) -> dict:
    """Pull the JSON object out of the reply and check its shape. Raises InvalidOutput. forgiving (the second try): one
    bad item is left out, the rest of an answer that was paid for stays."""
    try:
        data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError as e:
        raise InvalidOutput("no JSON object in reply") from e
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        raise InvalidOutput("summary missing")
    item = {"title": (str,), "owner": (str,), "due": (str,), "confidence": (int, float), "line": (int,)}
    area = data.get("area") if data.get("area") in ("work", "personal", "school", "other") else None
    conf = data.get("area_confidence")
    return {
        "title": clean_title(data.get("title")),
        "area": area,
        "area_confidence": float(conf) if area and isinstance(conf, (int, float)) and not isinstance(conf, bool) else None,
        "summary": data["summary"].strip(),
        "decisions": _items(data, "decisions", {"text": (str,), "line": (int,)}, forgiving),
        "tasks": _items(data, "tasks", item, forgiving),
        "waiting_on": _items(data, "waiting_on", item, forgiving),
        "people_facts": _items(data, "people_facts", {"person": (str,), "fact": (str,), "line": (int,)}, forgiving),
        "tags": [t.strip() for t in (data.get("tags") or [])[:3] if isinstance(t, str) and t.strip()]
        if isinstance(data.get("tags"), list) else [],
        "short_title": _short(data.get("short_title"), SHORT_MAX),
        "learning": data.get("learning") is True,   # a talk or class (LEARNING_DETECT); was dropped here until 2026-12-23
        "detailed": clean_detail(data["detailed"]) if isinstance(data.get("detailed"), str) and data["detailed"].strip() else None,
    }


def _short(v, cap: int) -> str | None:
    if not isinstance(v, str):
        return None
    v = re.sub(r"\s+", " ", v).strip().strip("\"'“”").rstrip(".").strip()
    return v[:cap].rstrip() or None


# Short / Detailed notes (Brian, 2026-11-20): Detailed is a longer, topic-by-topic version, made only on request.
DETAIL_SYSTEM = (
    "You write detailed notes of a recorded conversation for {me}, who was in it. Plain words, no filler, no guessing.\n"
    "Group the notes by topic in the order they came up. For each topic write a line '## <short topic name>' and then "
    "3 to 8 bullet lines starting with '- ' covering what was said, the reasons given, numbers, names, dates, open "
    "questions and anything agreed. Use speaker names as they appear in the transcript. End with '## Next steps' "
    "(bullets: who does what, by when) if there are any. Return only the notes, no preamble.")


def detail_system(me: str = "Brian") -> str:
    return DETAIL_SYSTEM.format(me=me)


def clean_detail(text: str) -> str:
    """Keep only heading and bullet lines (no preamble or closing remarks), at most 20,000 characters."""
    keep = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip().startswith(("## ", "- ", "* ")) or not ln.strip()]
    out = "\n".join(keep).strip()
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    return out[:20000]


_BARE = re.compile(r"^(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)$", re.I)


def clean_due(v) -> str | None:
    """A due phrase that's only a bare number ("2", "two") means nothing on its own (Brian, 2026-11-22: a task said
    "due 2"): drop it. Real phrases ("Friday", "in two weeks", "Nov 15") are kept as said."""
    if not isinstance(v, str) or not v.strip():
        return None
    v = v.strip()
    return None if _BARE.match(v) else v

