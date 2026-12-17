"""Every cut-off number in Phase 1 that a person chose while writing the code. None of them comes from a policy PDF.

They are collected here so Yusra and Sakina can review them in ONE place. Each one NEEDS SIGN-OFF: keep it, tune it with
test data, or replace it with a rule taken from the PDFs. Nothing was changed when the numbers were moved here: every value
is exactly what the code had before, so results are the same.

A "similarity" below is a number from 0 (nothing alike) to 1 (identical) that compares two pieces of text.
"""

# --- extractor.py: replacing the model's reworded description with the PDF's own sentence -----------------------------
SNAP_QUOTE_SHARE = 0.5     # the model's short quote is a word-for-word piece of a PDF line and covers at least this share of it: the criterion counts as the whole line
SNAP_MAX_NEW_WORDS = 1     # the description is replaced by the PDF line only if it has at most this many content words (4+ letters, or numbers) that the PDF line lacks
SNAP_SIMILARITY = 0.80     # a description at least this similar to a PDF line is replaced by that line

# --- verifier.py: how a description is compared with the PDF ---------------------------------------------------------
SAME_WORDING = 0.97        # at or above this similarity the description counts as the PDF's own text
FIX_WORDING = 0.70         # from here up to SAME_WORDING (and of similar length): small changes, code restores the PDF wording
PARAPHRASE = 0.60          # from here up to FIX_WORDING: a paraphrase (warning or info); below this: "not found in the PDF" (error)
FRAGMENT = 0.90            # a description that is one unbroken piece of the PDF text, covering at least this share of itself, counts as PDF wording
WAIVER_COVERAGE = 0.5      # share of a waiver sentence's words that a criterion must contain to count as that waiver
MIN_ITEM_WORDS = 8         # PDF lines with fewer words (headings, labels) are not treated as requirements in the "possibly missing" check
ONLY_DIAGNOSIS_MIN_ITEMS = 2   # warn "the only criterion is the diagnosis" when the PDF section has MORE than this many items
HEADING_MAX_WORDS = 20     # a line with "meets medical necessity if all the following" is a heading (not a missing requirement) only if it has fewer words than this

# --- fixer.py ---------------------------------------------------------------------------------------------------------
MIN_PRESERVED = 0.60       # a model fix is rejected unless at least this share of the old criteria survive

# --- reviewer.py ------------------------------------------------------------------------------------------------------
MAX_FINDINGS = 8           # the AI reviewer lists at most this many problems

# --- coordinator.py ---------------------------------------------------------------------------------------------------
AUTO_FIX_ROUNDS = 3        # default number of fix rounds one auto-fix click may run (it caps the money one click can spend)

# --- Still written directly in the code, NOT moved yet (also not from a PDF; say if you want them moved too) -----------
#   verifier.py   0.85   a page mismatch is reported only when the text is at least this similar to a PDF line
#   verifier.py   0.5    a missing page is filled in only when the best PDF line is at least this similar
#   verifier.py   0.6 and 1.6   "slightly changed wording" must be between 0.6x and 1.6x the length of the PDF line
#   verifier.py   2      parameter numbers up to this value are not checked against the PDF
#   verifier.py   0.5 and 0.25   a PDF line is "possibly missing" when less than 0.5 of its words are covered (a warning below 0.25)
#   extractor.py  0.6    a PDF line is accepted as the criterion's source when it is at least this similar
#   reader.py     0.6    a line repeated on at least this share of the pages is treated as a running header or footer
#   reader.py     4      a line of at most this many words that ends with a colon is a section label
