"""PART 2 - EXTRACTOR: one indication -> criteria tree. The model builds the structure; CODE then copies the exact PDF
wording and the page onto each criterion (the model's own retyped text and page guesses are not trusted)."""
from __future__ import annotations

import re

from difflib import SequenceMatcher

from phase1 import llm, prompts
from phase1.reader import Document, Indication, Item, norm
from phase1.cutoffs import SNAP_QUOTE_SHARE, SNAP_MAX_NEW_WORDS, SNAP_SIMILARITY

# SNAP_QUOTE_SHARE, SNAP_MAX_NEW_WORDS and SNAP_SIMILARITY now live in phase1/cutoffs.py (numbers we chose, not from a policy file).


def _walk(node):
    """Every criterion under a node. Skips anything that is not a node (the model sometimes puts text in `branches`)."""
    if not isinstance(node, dict):
        return
    if node.get("node_type") == "criterion":
        yield node
    for c in node.get("children") or []:
        yield from _walk(c)
    branches = node.get("branches")
    for b in (branches.values() if isinstance(branches, dict) else []):
        yield from _walk(b)


def find_item(items: list[Item], quote: str, description: str) -> tuple[Item | None, bool]:
    """The PDF item holding this criterion. (item, exact): exact is True when the quote sits verbatim inside the item."""
    q = norm(quote or "")
    if q:
        hits = [it for it in items if q in norm(it.text)]
        if hits:
            return hits[0], True
    d = norm(description or "")
    best = max(items, key=lambda it: SequenceMatcher(None, d, norm(it.text)).ratio(), default=None)
    if best and SequenceMatcher(None, d, norm(best.text)).ratio() >= 0.6:
        return best, False
    return None, False

def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if len(w) >= 4 or w.isdigit()}


def _covered_by(description: str, item_text: str) -> bool:
    """True when (almost) everything the description says is also in the PDF item, so replacing it with the item loses nothing."""
    return len(_content_words(description) - _content_words(item_text)) <= SNAP_MAX_NEW_WORDS


def ground(raw: dict, ind: Indication) -> list[str]:
    """Fill page + exact PDF wording on every criterion; returns plain-language flags for what could not be grounded."""
    flags: list[str] = []
    seen: dict[str, int] = {}
    placed = []   # (criterion, item, quote was verbatim, quote)
    for cs in raw.get("criteria_sets", []):
        for c in _walk(cs.get("root") or {}):
            cid = c.get("criterion_id") or "criterion"
            seen[cid] = seen.get(cid, 0) + 1
            if seen[cid] > 1:
                c["criterion_id"] = f"{cid}_{seen[cid]}"
            quote = c.pop("source_quote", "")
            if not quote and (c.get("source") or {}).get("page"):
                continue  # an unchanged criterion from an earlier draft keeps its page and wording
            item, exact = find_item(ind.items, quote, c.get("description", ""))
            if item is None:
                c["source"] = {"page": None, "section": ind.name, "policy": None}
                flags.append(f"{ind.indication_id}.{c['criterion_id']}: not found in the PDF text (page left empty)")
                continue
            c["source"] = {"page": item.page, "section": ind.name, "policy": None}
            placed.append((c, item, exact, quote))
    uses: dict[int, int] = {}
    for _, item, _, _ in placed:
        uses[id(item)] = uses.get(id(item), 0) + 1
    for c, item, exact, quote in placed:
        close = SequenceMatcher(None, norm(c.get("description", "")), norm(item.text)).ratio() >= SNAP_SIMILARITY
        # The quote sits verbatim in this PDF item, this criterion is the only one built from the item and the quote is most of it:
        # the PDF's own wording is the description, even when the model reworded it ("the model does not type policy text").
        whole = exact and uses[id(item)] == 1 and len(norm(quote)) >= SNAP_QUOTE_SHARE * len(norm(item.text))
        # Either way, never snap when the description says something the PDF line does not (a lead-in line whose a)/b) sub-items sit on
        # other lines, or a description that adds the drug class): snapping would replace the model's meaning with a shorter line.
        if (close or whole) and _covered_by(c.get("description", ""), item.text):
            c["description"] = item.text
    return flags


def extract(doc: Document, ind: Indication) -> tuple[dict, list[str]]:
    system = prompts.build_criteria_prompt(doc.template, ind.text, doc.sha256)
    user = f"Indication: {ind.name}\n\nSource text:\n{ind.text}"
    raw = llm.call_json(system, user, stage=f"extract_criteria[{ind.name}]")
    flags = ground(raw, ind)
    raw["indication_id"] = ind.indication_id
    return raw, flags
