"""PART 1 - READER: PDF -> pages -> relevant region -> indications, each with numbered text items and page numbers.
Plain code. The model is used once, to list the indication names (llm.call_json). Payer quirks come from payer_profiles/."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

from phase1 import llm
from phase1.prompts import DISCOVER_SYSTEM

ROOT = Path(__file__).resolve().parent.parent
Line = tuple[int, str]  # (page number starting at 1, text)


@dataclass
class Item:
    """One requirement-sized piece of PDF text (a bullet, a numbered line, a sentence group)."""
    page: int
    text: str


@dataclass
class Indication:
    indication_id: str
    name: str
    lines: list[Line]
    items: list[Item]

    @property
    def text(self) -> str:
        return "\n".join(t for _, t in self.lines)


@dataclass
class Document:
    pdf_path: str
    sha256: str
    payer_id: str
    template: dict
    lines: list[Line]
    region: list[Line]
    raw_text: str = ""     # every line incl. running headers (dates, line of business live there)
    indications: list[Indication] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"\(.*?\)", "", name).lower()).strip("_")


def load_profile(payer_id: str) -> dict:
    return json.loads((ROOT / "payer_profiles" / f"{payer_id}.json").read_text(encoding="utf-8"))


def read_lines(pdf_path: str, strip_repeated: bool = True) -> list[Line]:
    """All lines with their page. Odd spaces fixed; lines repeated on most pages (running headers/footers) removed."""
    with fitz.open(pdf_path) as pdf:
        pages = [p.get_text().replace(" ", " ") for p in pdf]
    per_page = [[ln.strip() for ln in t.split("\n") if ln.strip()] for t in pages]
    repeated = set()
    if strip_repeated and len(pages) >= 3:
        counts = Counter(norm(ln) for lines in per_page for ln in set(lines))
        repeated = {k for k, c in counts.items() if c >= 0.6 * len(pages) and k}
    out: list[Line] = []
    for n, lines in enumerate(per_page, 1):
        out += [(n, ln) for ln in lines if norm(ln) not in repeated and not re.match(r"^Page:? \d+ of \d+$", ln)]
    return out


def pick_template(profile: dict, text: str, warnings: list[str]) -> dict:
    hits = [t for t in profile["templates"] if any(n in text for n in t["detect"].get("must_contain_any", []))]
    if len(hits) != 1:
        warnings.append(f"template detection matched {len(hits)} templates; using {(hits or profile['templates'])[0]['template_id']}")
    return (hits or profile["templates"])[0]


def _heading_key(s: str) -> str:
    return norm(re.sub(r"^\d+\.\s*", "", s).rstrip(":"))


def select_region(lines: list[Line], template: dict) -> list[Line]:
    """Keep the criteria part of the policy; drop background, references, disclaimers (headings come from the profile)."""
    span = template.get("criteria_span")
    if span:  # Humana: from the first indication-name line to the last "Back to top"
        start_m, end_m = span["block_start_marker"], span["block_end_marker"]
        first = next((i for i, (_, t) in enumerate(lines) if start_m in t), None)
        last = max((i for i, (_, t) in enumerate(lines) if end_m in t), default=None)
        if first is not None and last is not None and last > first:
            return lines[max(first - 1, 0): last + 1]
    sm = template.get("section_map", {})
    keep = {_heading_key(h) for hs in sm.get("keep", {}).values() for h in hs}
    skip = {_heading_key(h) for h in sm.get("skip", [])}
    out, on = [], True
    for ln in lines:
        k = _heading_key(ln[1])
        if k in skip:
            on = False
        elif k in keep:
            on = True
        if on:
            out.append(ln)
    return out


_MARK = re.compile(r"^(?:[•●◦▪*\-–—]\s*|\(?[A-Za-z0-9]{1,4}[.)](?:\s+|$)|(?:Criteria|Exclusion)\s*#\d+)")   # "2." alone on a line is a marker too
_LEAD = re.compile(r"^(?:(?:Criteria|Exclusion)\s*#\d+\s*|[•●◦▪\-–—]\s*|\(?[A-Za-z0-9]{1,4}[.)](?:\s+|$))")
_ABBREV_END = re.compile(r"\b(?:e\.g|i\.e|etc|vs)\.$", re.I)   # a line ending like this is not the end of a sentence


def _join(parts: list[str]) -> str:
    """Join wrapped lines with a space, but not after a line-end hyphen ('allele-' + 'mismatched' -> 'allele-mismatched')."""
    out = parts[0]
    for x in parts[1:]:
        out += x if out.endswith(("\u2010", "-")) else " " + x
    return out


def drop_boilerplate_note(lines: list[Line], template: dict) -> list[Line]:
    """Remove the payer's fixed exclusions NOTE (profile: exclusion_section.boilerplate_prefix) from an indication's text.
    The coordinator records it once at record level, so the model must not turn it into a criterion."""
    boiler = norm((template.get("exclusion_section") or {}).get("boilerplate_prefix") or "")[:40]
    if not boiler:
        return lines
    out, skipping = [], False
    for p, t in lines:
        if not skipping and boiler and norm(t).startswith(boiler):
            skipping = True
        if not skipping:
            out.append((p, t))
        elif t.rstrip().endswith("."):
            skipping = False
    return out


def _is_label(t: str, labels: frozenset) -> bool:
    """A section label, not requirement text: 'Reauthorization', 'Covered Doses:', 'ICD-10:'. Labels = the profile's phase words,
    or any short line (4 words or fewer) that ends with a colon."""
    t = t.strip()
    return bool(t) and (norm(t.rstrip(":")) in labels or (t.endswith(":") and len(t.split()) <= 4))


def split_items(lines: list[Line], labels: frozenset = frozenset()) -> list[Item]:
    """Group lines into requirement-sized items: a new item starts at a bullet/number marker, after a sentence end, and around labels."""
    items: list[Item] = []
    cur: list[str] = []
    page = 1

    def flush():
        nonlocal cur
        if cur:
            items.append(Item(page, _join(cur)))
            cur = []

    for p, t in lines:
        lab = _is_label(t, labels)
        if cur and (lab or _MARK.match(t) or (cur[-1].rstrip().endswith((".", "?", ":", "!")) and not _ABBREV_END.search(cur[-1].rstrip()))):
            flush()
        if not cur:
            page = p
        cur.append(t)
        if lab:
            flush()
    flush()
    for it in items:
        it.text = _LEAD.sub("", it.text, count=1).strip()
    return [it for it in items if it.text]


def discover(region: list[Line]) -> list[dict]:
    text = "\n".join(t for _, t in region)
    out = llm.call_json(DISCOVER_SYSTEM, text, stage="discover_indications", max_tokens=8192, effort="low")
    return out.get("indications", [])


def _list_lines(region: list[Line], template: dict) -> set[int]:
    """Line numbers of the policy's up-front list of conditions (profile: conditions_list start/end markers).
    Those bullets name every indication but hold no criteria, so a heading must never be matched there."""
    cl = template.get("conditions_list") or {}
    a, b = cl.get("start_marker"), cl.get("end_marker")
    if not (a and b):
        return set()
    i = next((n for n, (_, t) in enumerate(region) if a in t), None)
    if i is None:
        return set()
    j = next((n for n in range(i, len(region)) if b in region[n][1]), None)
    return set(range(i, (j if j is not None else i) + 1))


def _exclusion_heading(template: dict):
    """Compiled regex of the policy's 'conditions NOT covered' heading (profile: exclusion_section.heading_pattern), or None."""
    pat = (template.get("exclusion_section") or {}).get("heading_pattern")
    if not pat:
        return None
    try:
        return re.compile(rf"\s*(?:{pat.replace('<Drug>', '.+?')})\s*:?\s*", re.I)
    except re.error:
        return None


def _section_stops(template: dict) -> set[str]:
    """Headings that end the 'not covered' list: every skipped section and every kept section except the exclusions one."""
    sm = template.get("section_map", {})
    stop = {_heading_key(h) for h in sm.get("skip", [])}
    for name, hs in sm.get("keep", {}).items():
        if name != "exclusions":
            stop |= {_heading_key(h) for h in hs}
    return stop


def _exclusion_span(region: list[Line], template: dict) -> tuple[int, int] | None:
    """(first, last+1) line numbers in `region` of the 'Conditions Not Covered' heading and its list, or None.
    These lines are record-level exclusions (not_covered_items); they must never be read as an indication or as part of one."""
    head = _exclusion_heading(template)
    if head is None:
        return None
    start = next((i for i, (_, t) in enumerate(region) if head.fullmatch(t)), None)
    if start is None:
        return None
    stop = _section_stops(template)
    end = next((j for j in range(start + 1, len(region)) if _heading_key(region[j][1]) in stop), len(region))
    return start, end


def _end_markers(template: dict) -> set[str]:
    """Headings after which no indication text continues: coding tables, appendix, history (profile section names)."""
    keep = template.get("section_map", {}).get("keep", {})
    return {_heading_key(h) for name, hs in keep.items() if any(w in name for w in ("history", "revision", "code", "appendix")) for h in hs}


def _find_heading(region: list[Line], skip: set, quotes: list, start: int, taken: set, limit: int | None = None) -> int | None:
    """Line number of an indication's heading in `region`, or None. `quotes` are what the AI gave as the heading quote and the
    indication's name. Tried in this order, so a precise match always beats a loose one:
      1. a quote sits inside one line, from the last heading on (the original rule: when it finds the heading, nothing else changes);
      2. the same, but anywhere before that (the AI listed the conditions out of order);
      3. the line is the START of a longer quote (the AI copied the heading plus the line after it), from the last heading on;
      4. the same, anywhere before that.
    Steps 2 to 4 only look above `limit` (the first coding / appendix / history table): a heading never sits inside those tables.
    Lines of the up-front conditions list (`skip`) and lines already used as a heading (`taken`) never match."""
    qs = [q for q in (norm(x or "") for x in quotes) if q]
    if not qs:
        return None
    n = len(region)
    top = n if limit is None else min(n, limit)

    def inside(i):
        return any(q in norm(region[i][1]) for q in qs)

    def heads_quote(i):
        line = norm(region[i][1])
        return len(line.split()) >= 2 and any(q.startswith(line) for q in qs)

    def first(test, lo, hi):
        return next((i for i in range(lo, hi) if i not in skip and i not in taken and test(i)), None)

    for found in (first(inside, start, n), first(inside, 0, min(start, top)),
                  first(heads_quote, start, top), first(heads_quote, 0, min(start, top))):
        if found is not None:
            return found
    return None


def not_covered_items(doc: Document) -> list[dict]:
    """The policy's own list of conditions that are NOT covered (profile: exclusion_section.heading_pattern) -> one record-level
    exclusion per item, as in samples_rr/xolair__cigna__commercial.json. Two layouts: numbered items (Cigna 'CONDITIONS NOT COVERED')
    and a plain list under a sentence (UHC '<Drug> is unproven and not medically necessary for the treatment of:').
    Pure code: nothing is paraphrased, the PDF's own text is copied. Humana has no such list: its exclusions are real criteria."""
    head = _exclusion_heading(doc.template)
    if head is None:
        return []
    stop = _section_stops(doc.template)
    start = next((i for i, (_, t) in enumerate(doc.lines) if head.fullmatch(t)), None)
    if start is None:
        return []
    heading_text = doc.lines[start][1].strip().rstrip(":")
    body: list[Line] = []
    for p, t in doc.lines[start + 1:]:
        if _heading_key(t) in stop:
            break
        if t.strip() and not re.match(r"^\s*Page \d+ of \d+", t):
            body.append((p, t))
    section = heading_text.title() if heading_text.isupper() else heading_text
    numbered = any(re.match(r"^\d+\.\s+\S", t) for _, t in body)
    items: list[tuple[int, list[str]]] = []
    for p, t in body:
        if not numbered:
            t = _LEAD.sub("", t, count=1).strip()
        starts_item = bool(re.match(r"^\d+\.\s+\S", t)) if numbered else not (items and t[:1].islower())   # plain list: a lowercase line continues the previous item
        if starts_item:
            items.append((p, [t]))
        elif items:
            items[-1][1].append(t)
    out = []
    for page, parts in items:
        if numbered:
            text = _LEAD.sub("", _join(parts), count=1).strip()
            title, _, rest = text.partition(". ")
        else:
            title, rest = _join(parts).strip(), heading_text
        out.append({"indication_name": title.strip().rstrip("."), "reason": "unproven",
                    "source": {"page": page, "section": section, "policy": None}, "notes": rest.strip()[:400]})
    return out


def read(pdf_path: str, payer_id: str) -> Document:
    warnings: list[str] = []
    lines = read_lines(pdf_path)
    profile = load_profile(payer_id)
    template = pick_template(profile, "\n".join(t for _, t in lines), warnings)
    region = select_region(lines, template)
    raw_text = "\n".join(t for _, t in read_lines(pdf_path, strip_repeated=False))
    doc = Document(pdf_path, hashlib.sha256(Path(pdf_path).read_bytes()).hexdigest(), payer_id, template, lines, region,
                   raw_text=raw_text, warnings=warnings)
    span = _exclusion_span(region, template)
    discover_region = [ln for i, ln in enumerate(region) if not span or not (span[0] <= i < span[1])]   # the "not covered" list holds no criteria
    found = discover(discover_region)
    covered_no = {norm(e["indication_name"]) for e in not_covered_items(doc)}
    kept_found = []
    for d in found:
        if norm(d.get("indication_name", "")) in covered_no:
            warnings.append(f"'{d.get('indication_name')}' is in the policy's own 'not covered' list, so it is a record-level exclusion, not an indication; skipped")
        else:
            kept_found.append(d)
    found = kept_found
    skip = _list_lines(region, template)  # the 'Condition(s) listed in policy' bullets repeat every indication name
    ends = _end_markers(template)
    limit = next((i for i, (_, t) in enumerate(region) if _heading_key(t) in ends), None)   # first coding / appendix / history table
    starts, pos = [], 0
    for d in found:
        i = _find_heading(region, skip, [d.get("heading_quote"), d["indication_name"]], pos, {s[0] for s in starts}, limit)
        if i is None:
            warnings.append(f"could not find the heading of '{d['indication_name']}' in the PDF text (the AI quoted: '{d.get('heading_quote')}'); skipped")
            continue
        if span and span[0] <= i < span[1]:   # its heading sits inside the 'Conditions Not Covered' list: a record-level exclusion, not an indication
            warnings.append(f"'{d['indication_name']}' is listed under the policy's 'not covered' section, so it is a record-level exclusion, not an indication; skipped")
            continue
        starts.append((i, d["indication_name"]))
        pos = max(pos, i + 1)
    starts.sort()   # an indication found out of order (or by the wider search) still ends where the next one begins
    used: set[str] = set()
    kw = (template.get("phase_detection") or {}).get("keywords") or {}
    labels = frozenset(norm(w) for ws in kw.values() for w in (ws if isinstance(ws, list) else [ws]))
    keep = template.get("section_map", {}).get("keep", {})
    tail = _end_markers(template)
    for n, (i, name) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(region)
        if span and i < span[0] < end:
            end = span[0]   # the 'Conditions Not Covered' list is not part of the indication above it
        cut = next((j for j in range(i + 1, end) if _heading_key(region[j][1]) in tail), end)   # history, coding and appendix tables are not criteria
        sl = drop_boilerplate_note(region[i:cut], template)
        iid, k = slugify(name), 2
        while iid in used:
            iid, k = f"{slugify(name)}_{k}", k + 1
        used.add(iid)
        doc.indications.append(Indication(iid, name, sl, split_items(sl, labels)))
    return doc
