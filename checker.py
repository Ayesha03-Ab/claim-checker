"""claim-checker: which parts of an AI answer does a reference document support?

Deterministic, stdlib-only. Pipeline:
  1. split the answer into small claims (sentences, then clauses joined by and/but/;)
  2. split the reference into sentences
  3. for each claim, find the reference sentence that covers the most of its content words
  4. turn coverage + number/negation checks into a verdict

Usage:
  python3 checker.py examples/policy.txt examples/mixed.txt
  python3 checker.py examples/policy.txt examples/mixed.txt --json
Exit code is 1 if any claim is unsupported, contradicted or off topic.
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict

SUPPORTED, PARTIAL, UNSUPPORTED = "supported", "partial", "unsupported"
CONTRADICTED, OFF_TOPIC, SKIPPED = "contradicted", "off_topic", "skipped"
PROBLEMS = {UNSUPPORTED, CONTRADICTED, OFF_TOPIC}

# Tunable thresholds (fraction of a claim's content words found in one reference sentence).
SUPPORT_AT = 0.75      # >= this: supported
PARTIAL_AT = 0.50      # >= this: partial; below: unsupported
CONFLICT_AT = 0.50     # need at least this much overlap before calling a number/negation clash a contradiction
OFF_TOPIC_BELOW = 0.15 # fraction of claim words found anywhere in the reference

STOPWORDS = set("""
a an the is are was were be been being am of to in on at by for with from as and or but if
then so that this these those it its you your we our us they their i me my can could may might
will would shall should do does did have has had also just any all some such there here which
who whom what when where how than into about over under up out other too very more most
hope help helps helpful thank thanks please sure happy glad let know feel free_to
""".split())
NEGATIONS = {"not", "no", "never", "without", "nor", "none", "neither"}
FILLER_MIN_WORDS = 2  # a "claim" with fewer content words than this is chit-chat, not checked

NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "twelve": "12", "fourteen": "14", "fifteen": "15",
    "twenty": "20", "thirty": "30", "sixty": "60", "ninety": "90",
}


@dataclass
class ClaimResult:
    claim: str
    verdict: str
    score: float                      # share of claim's content words found in the best reference sentence
    evidence: str = ""                # best-matching reference sentence
    reason: str = ""
    missing_terms: list = field(default_factory=list)


@dataclass
class Report:
    claims: list
    omitted: list                     # reference sentences that look important but the answer never touched

    @property
    def ok(self):
        return not any(c.verdict in PROBLEMS for c in self.claims)


# ---------- text helpers ----------

def split_reference(text):
    parts = re.split(r"\n+|(?<=[.!?])\s+|;\s*", text)
    return [re.sub(r"^[\-*\u2022\d.)\s]+", "", p).strip() for p in parts if p.strip()]


def split_claims(answer):
    out = []
    for sent in split_reference(answer):
        for piece in re.split(r",\s+(?:and|but)\s+|\s+but\s+", sent):
            piece = piece.strip(" ,")
            if piece:
                out.append(piece)
    return out


def stem(w):
    if w.endswith("ss") or len(w) <= 3:
        return w
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":
        w = w[:-1]  # shipp -> ship
    return w


def tokens(text):
    t = text.lower().replace("cannot", "can not").replace("n't", " not")
    return [NUMBER_WORDS.get(w, w) for w in re.findall(r"\d+(?:\.\d+)?|[a-z]+", t)]


def analyse(text):
    """-> (content words incl. numbers, numbers, negation parity)"""
    toks = tokens(text)
    negs = sum(1 for t in toks if t in NEGATIONS)
    nums = {t for t in toks if t[0].isdigit()}
    words = {stem(t) if not t[0].isdigit() else t
             for t in toks if t not in STOPWORDS and t not in NEGATIONS}
    return words, nums, negs % 2


# ---------- core ----------

def check_claim(claim, ref_sentences, ref_vocab):
    words, nums, neg = analyse(claim)
    if len(words) < FILLER_MIN_WORDS:
        return ClaimResult(claim, SKIPPED, 0.0, reason="too short / chit-chat, nothing to verify")

    best, best_cov, best_info = "", -1.0, None
    for s in ref_sentences:
        sw, sn, sneg = analyse(s)
        cov = len(words & sw) / len(words)
        if cov > best_cov or (cov == best_cov and len(words & sw) > len(words & best_info[0])):
            best, best_cov, best_info = s, cov, (sw, sn, sneg)
    sw, sn, sneg = best_info
    missing = sorted(words - sw)

    if len(words & ref_vocab) / len(words) < OFF_TOPIC_BELOW:
        return ClaimResult(claim, OFF_TOPIC, round(best_cov, 2),
                           reason="almost none of this appears anywhere in the reference",
                           missing_terms=missing)

    if best_cov >= CONFLICT_AT:
        if nums - sn and sn:
            return ClaimResult(claim, CONTRADICTED, round(best_cov, 2), best,
                               f"number mismatch: answer says {sorted(nums - sn)}, reference says {sorted(sn)}",
                               missing)
        if neg != sneg and best_cov >= 0.6:
            return ClaimResult(claim, CONTRADICTED, round(best_cov, 2), best,
                               "negation mismatch: answer and reference disagree on yes/no", missing)

    # numbers the reference sentence never mentions are new, unverified detail
    new_numbers = nums - sn
    if best_cov >= SUPPORT_AT and not new_numbers:
        return ClaimResult(claim, SUPPORTED, round(best_cov, 2), best, "covered by reference", missing)
    if best_cov >= PARTIAL_AT:
        why = "adds detail the reference does not state" + (f" (numbers {sorted(new_numbers)})" if new_numbers else "")
        return ClaimResult(claim, PARTIAL, round(best_cov, 2), best, why, missing)
    return ClaimResult(claim, UNSUPPORTED, round(max(best_cov, 0), 2), best,
                       "no reference sentence covers this", missing)


IMPORTANT = re.compile(r"\b(must|only|cannot|not|unless|except|within|otherwise|required?|free|no)\b|\d", re.I)


def find_omissions(ref_sentences, results, answer_words):
    """Reference sentences with conditions/limits/numbers that share topic words with the
    answer but were never used as evidence. Heuristic: a hint, not a verdict."""
    used = {r.evidence for r in results if r.verdict in (SUPPORTED, PARTIAL, CONTRADICTED)}
    out = []
    for s in ref_sentences:
        sw, _, _ = analyse(s)
        if s not in used and IMPORTANT.search(s) and len(sw & answer_words) >= 2:
            out.append(s)
    return out


def check(reference, answer):
    ref_sentences = split_reference(reference)
    ref_vocab = set().union(*(analyse(s)[0] for s in ref_sentences)) if ref_sentences else set()
    results = [check_claim(c, ref_sentences, ref_vocab) for c in split_claims(answer)]
    # "off topic" describes a whole answer. If other claims do engage with the reference,
    # a stray unrelated claim is just an unsupported addition.
    checkable = [r for r in results if r.verdict != SKIPPED]
    if any(r.verdict != OFF_TOPIC for r in checkable):
        for r in checkable:
            if r.verdict == OFF_TOPIC:
                r.verdict, r.reason = UNSUPPORTED, "not found in the reference (it adds new information)"
    answer_words = analyse(answer)[0]
    return Report(results, find_omissions(ref_sentences, results, answer_words))


# ---------- CLI ----------

ICON = {SUPPORTED: "[ok]  ", PARTIAL: "[~~]  ", UNSUPPORTED: "[??]  ",
        CONTRADICTED: "[XX]  ", OFF_TOPIC: "[off] ", SKIPPED: "[--]  "}


def render(report):
    lines = []
    for c in report.claims:
        lines.append(f"{ICON[c.verdict]}{c.verdict.upper():<12} {c.claim}")
        lines.append(f"        why: {c.reason}")
        if c.evidence and c.verdict != UNSUPPORTED:
            lines.append(f"        ref: {c.evidence}")
    if report.omitted:
        lines.append("\nPossibly left out (reference sentences with limits/conditions):")
        lines += [f"  - {o}" for o in report.omitted]
    lines.append("\nOVERALL: " + ("answer is backed by the reference" if report.ok
                                  else "answer contains claims the reference does not back"))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="Check an AI answer against a reference document.")
    p.add_argument("reference")
    p.add_argument("answer")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    with open(a.reference, encoding="utf-8") as f:
        ref = f.read()
    with open(a.answer, encoding="utf-8") as f:
        ans = f.read()
    report = check(ref, ans)
    if a.json:
        print(json.dumps({"ok": report.ok, "claims": [asdict(c) for c in report.claims],
                          "omitted": report.omitted}, indent=2))
    else:
        print(render(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
