"""Lookups on vocab/vocab.json: does this chart medication match that drug? Plain string/code matching."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_VOCAB = os.path.join(os.path.dirname(HERE), "vocab", "vocab.json")


def _word_in(word, text):
    return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None


class Vocab:
    def __init__(self, path=DEFAULT_VOCAB):
        self.v = json.load(open(path, encoding="utf-8"))
        self.drugs = self.v["drugs"]
        self.measures = {k: m for k, m in self.v["measures"].items() if not k.startswith("_")}

    # ---- medications
    def med_matches(self, med, ingredient, products=None):
        """True if a chart medication (display + RxNorm) is this ingredient (or one of the given brand products)."""
        disp = (med.get("display") or "").lower()
        if products:
            return any(_word_in(p.lower(), disp) for p in products)
        d = self.drugs.get(ingredient, {})
        if med.get("rxnorm") and med["rxnorm"] in d.get("rxnorm", []):
            return True
        return any(_word_in(n.lower(), disp) for n in d.get("names", []))

    def ingredient_of(self, med, candidates=None):
        for ing in (candidates or self.drugs):
            if self.med_matches(med, ing):
                return ing
        return None

    def max_dose_mg_week(self, ingredient):
        return self.drugs.get(ingredient, {}).get("max_dose_mg_week")

    def allergy_matches(self, allergy, ingredient):
        d = self.drugs.get(ingredient, {})
        for c in allergy.get("codes", []):
            if c.get("code") in d.get("rxnorm", []) or any(_word_in(n.lower(), (c.get("display") or "").lower()) for n in d.get("names", [])):
                return True
        return False

    # ---- labs
    def loinc(self, measure):
        return self.measures.get(measure, {}).get("loinc", [])

    # ---- encounters
    def encounter_matches(self, enc, etype):
        e = self.v["encounters"].get(etype, {})
        return enc.get("class") in e.get("class", []) or bool(set(enc.get("type_codes", [])) & set(e.get("type_snomed", []) + e.get("snomed", [])))

    # ---- payers
    def payer_token(self, payer_name):
        n = (payer_name or "").lower()
        for token, words in self.v.get("payers", {}).items():
            if token.startswith("_"):
                continue
            if any(w in n for w in words):
                return token
        return None
