"""The one place the backend reaches into Sakina's matcher code (MATCHER_DIR/matcher).

Her code is used as it is, read from her cloned repo, never copied. After a `git pull` in her folder,
restart the backend and it uses the new version.
"""
import sys
from functools import lru_cache

from .. import config

if str(config.MATCHER_DIR) not in sys.path:
    sys.path.insert(0, str(config.MATCHER_DIR))

from matcher import engine  # noqa: E402  (Sakina's package; needs the line above first)
from matcher.chart_reader_synthea import load_practitioners, read_chart  # noqa: E402,F401
from matcher.vocab import Vocab  # noqa: E402

find_request, payer_on, pick_record, evaluate = engine.find_request, engine.payer_on, engine.pick_record, engine.evaluate
not_covered_reason = engine.not_covered_reason       # product forms a record does not cover (vocab: record_product_limits)


@lru_cache(maxsize=1)
def vocab() -> Vocab:
    """Sakina's vocab/vocab.json (drug names, payer names, disease codes), read once."""
    return Vocab(str(config.MATCHER_DIR / "vocab" / "vocab.json"))