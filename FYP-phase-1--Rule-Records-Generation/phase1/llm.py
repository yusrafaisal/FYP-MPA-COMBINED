"""The ONLY file that talks to OpenAI. Every call is counted and checked against a spending cap BEFORE it is sent.

  MAX_SPEND_USD   spending cap for this Python process (default 1.00)
  OPENAI_MODEL    model name (default gpt-5-mini)
Tests (and dry runs) replace the real call with `set_backend(fn)`; fn(system, user, stage) -> (dict, tokens_in, tokens_out).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import defaultdict

PRICE_IN_PER_M = 0.25    # gpt-5-mini, USD per 1M input tokens (same figures the old engine used)
PRICE_OUT_PER_M = 2.00   # USD per 1M output tokens
MODEL = os.environ.get("OPENAI_MODEL", "gpt-5-mini")


class SpendCapExceeded(RuntimeError):
    pass


_backend = None
_spent = 0.0
_reserved = 0.0   # money set aside for calls that are running right now
_lock = threading.Lock()
_stats: dict[str, list] = defaultdict(lambda: [0, 0, 0, 0.0])  # stage -> calls, tokens_in, tokens_out, seconds


def set_backend(fn) -> None:
    global _backend
    _backend = fn


def reset() -> None:
    global _spent, _reserved
    _spent = 0.0
    _reserved = 0.0
    _stats.clear()


def cap() -> float:
    return float(os.environ.get("MAX_SPEND_USD", "1.00"))


def spent() -> float:
    return _spent


def report() -> str:
    lines = [f"  {s:<40} calls={c[0]:<3} in={c[1]:<7} out={c[2]:<7} {c[3]:.1f}s" for s, c in _stats.items()]
    return "\n".join(lines + [f"  spent ${_spent:.4f} of cap ${cap():.2f}"])


def _client():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    from openai import OpenAI
    return OpenAI(timeout=120)


def _real_call(system: str, user: str, stage: str, max_tokens: int, effort: str):
    kwargs = dict(model=MODEL, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                  response_format={"type": "json_object"}, max_completion_tokens=max_tokens)
    if MODEL.startswith(("gpt-5", "o3", "o4")):
        kwargs["reasoning_effort"] = effort
    for attempt in range(2):
        try:
            r = _client().chat.completions.create(**kwargs)
            break
        except Exception as e:  # connection / rate-limit errors: wait and retry, then give up loudly
            if attempt == 1:
                raise
            time.sleep(5 * (attempt + 1))
    choice = r.choices[0]
    if choice.finish_reason == "length":
        raise RuntimeError(f"{stage}: the answer was cut off (max_tokens={max_tokens}); not using a partial answer")
    text = re.sub(r"```(?:json)?|```", "", choice.message.content or "").strip()
    return json.loads(text), r.usage.prompt_tokens, r.usage.completion_tokens


def call_json(system: str, user: str, stage: str, max_tokens: int = 16000, effort: str = "medium") -> dict:
    """One model call that must return a JSON object. Raises SpendCapExceeded instead of going over the cap."""
    global _spent, _reserved
    est_in = (len(system) + len(user)) / 4
    est_cost = est_in / 1e6 * PRICE_IN_PER_M + max_tokens / 1e6 * PRICE_OUT_PER_M   # worst case: input plus the longest allowed answer
    with _lock:   # check and reserve in one step, so parallel workers cannot all pass the check before any call finishes
        if _spent + _reserved + est_cost > cap():
            raise SpendCapExceeded(f"spent ${_spent:.3f} (+ ${_reserved:.3f} in running calls), cap ${cap():.2f}: refusing to call for {stage}")
        _reserved += est_cost
    t0 = time.time()
    fn = _backend or (lambda s, u, st: _real_call(s, u, st, max_tokens, effort))
    try:
        out, tin, tout = fn(system, user, stage)
    except BaseException:
        with _lock:
            _reserved -= est_cost
        raise
    with _lock:
        _reserved -= est_cost
        _spent += tin / 1e6 * PRICE_IN_PER_M + tout / 1e6 * PRICE_OUT_PER_M
        st = _stats[stage.split("[")[0]]
        st[0] += 1; st[1] += tin; st[2] += tout; st[3] += time.time() - t0
    raw_dir = os.environ.get("LLM_RAW_DIR")   # optional: keep every model answer so a bad run can be looked at afterwards
    if raw_dir:
        try:
            os.makedirs(raw_dir, exist_ok=True)
            with _lock, open(os.path.join(raw_dir, "model_answers.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"stage": stage, "tokens_in": tin, "tokens_out": tout, "answer": out}, ensure_ascii=False) + "\n")
        except OSError:
            pass
    if not isinstance(out, dict):
        raise ValueError(f"{stage}: expected a JSON object, got {type(out).__name__}")
    return out
