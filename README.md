# claim-checker

Given a **reference document** (e.g. a support policy) and an **AI answer**, say which
claims in the answer the document backs and which it doesn't. No dependencies, no API.

```bash
python3 checker.py examples/policy.txt examples/mixed.txt   # run it
python3 -m unittest -v                                      # test it
```
`--json` gives machine-readable output. Exit code is 1 when the answer has a problem claim.

## How it works
1. **Split the answer into claims**: sentences, then clauses joined by `, and` / `, but` / `;`.
   ("we return in 30 days, and we send an email" is two claims, one true and one invented.)
2. **Split the reference into sentences.**
3. **Match**: normalise (lowercase, drop stopwords, crude stemming, number words -> digits) and
   find the reference sentence that contains the largest share of the claim's content words.
4. **Verdict** for each claim:

| verdict | rule |
|---|---|
| `supported` | >= 75% of the claim's content words are in one reference sentence, and no new numbers |
| `partial` | 50-75% covered, or covered but adds a number the reference never states |
| `unsupported` | < 50% covered by any sentence |
| `contradicted` | good overlap with a sentence, but a **number differs** (60 vs 30 days) or **negation flips** (can vs cannot) |
| `off_topic` | the whole answer shares almost no vocabulary with the reference |
| `skipped` | chit-chat ("Hope this helps!") |

**Omissions (stretch):** reference sentences containing limits/conditions (`only`, `cannot`,
`within`, numbers...) that share topic words with the answer but weren't used as evidence are
listed as "possibly left out". It's a hint, not a verdict.

## Examples (`examples/`, reference is `policy.txt`)
| file | what it shows | result |
|---|---|---|
| `supported.txt` | faithful answer | supported, supported |
| `unsupported.txt` | invented warranty + store exchanges | unsupported x2 |
| `mixed.txt` | 2 true claims + invented "confirmation email" | supported, **unsupported**, supported |
| `contradicts.txt` | 60 days; final-sale items returnable | contradicted x2 |
| `offtopic.txt` | Berlin / football | off_topic |

## Where it gets it wrong (known limits)
- **Synonyms / paraphrase**: "money goes back to your card" vs "refund issued to the original
  payment method" shares few words, so a *true* claim can come out unsupported. Biggest weakness.
- **Word overlap isn't meaning**: "Customers cannot return items" scores well against "Customers may
  return items", and only the negation rule saves it. Other flips ("before" vs "after", "free" vs
  "paid", "always" vs "sometimes") are missed and would show as `supported`.
- **Claims spanning two reference sentences** are matched against one sentence at a time, so they
  score as partial/unsupported.
- **Splitting is naive**: abbreviations ("e.g.") break sentences; unusual clause structure isn't split.
- **Omissions are noisy**: any limit-bearing sentence that shares two words with the answer gets listed.
- Thresholds (0.75 / 0.5 / 0.15) were tuned on five hand-written cases, not real data.

### Failures I actually observed (probed after the tests passed)
- "Your money goes back to your card." is **true** but comes out `off_topic` (no shared words).
- "Customers may return **used** items within 30 days..." comes out `supported` (0.90) even though
  the policy says **unused**. One-word meaning flips that aren't numbers or "not" slip through.
- "Return shipping is paid by the customer for defective items." (wrong: it's free) is only `partial`,
  not `contradicted`.

## One thing I'd change
Replace word overlap with an entailment model (or an LLM judge) to decide supported/contradicted,
and keep this deterministic version as a cheap first pass and as a baseline to measure it against.
