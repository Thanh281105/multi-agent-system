# Held-out 8 results (books-v5, rules-v4)

Status: r2 is **not a valid measurement** (kept for the record). r3 below is
the measurement after the fix, but it is **not blind** and has one repetition.

## Runs

- `heldout8` (first run) was stopped at 210 of 480 cells. About 16% of
  multi-agent turns failed: the new coverage check used up the per-turn model
  call allowance, so the draft repair was refused. Fixed in 7817e41. While
  debugging, the question texts of 3 failing cases were read.
- `heldout8-r2` ran all 40 cases × 4 repetitions × 3 variants after the fix
  (run $3.55, judge about $0.24; 575 turns scored, 1 judge format error).

| Variant | Task completion | Tokens per turn |
|---|---:|---:|
| sa_rag | 0.107 | 5,001 |
| ma_rag | 0.117 | 8,480 |
| hybrid_rag | 0.112 | 6,048 |

H1 (hybrid − MA) −0.51 [−4.17; 3.06] and H2 (token reduction 0.287) were not
met. Routing: 79 turns sent to MA, 113 to SA.

## Why these numbers are invalid

Scores were far below earlier held-out sets (about 0.28–0.35). The failed
turns show answers that cite only a note's heading ("# 1Q84") or say the
source does not give the detail, although the note holds it.

Cause: books-v5 notes run to about 1,600 characters per chunk. The answer step
capped each extract at 1,000 characters and, when a chunk was longer, kept the
first sentence that fit, which was the Markdown heading. The draft model so
never saw the "Giới thiệu chi tiết" section, which is where all 52 knowledge
facts of this set come from. books-v4 notes (about 540 characters) fit under
the cap, so earlier sets did not show the bug. It hit all three variants.

Fixed in e21d1e4 (show the full chunk when it fits; never pick a bare heading).
The fix has not been benchmarked yet.

## heldout8-r3 (after e21d1e4)

Same 40 cases (plus 9 follow-up turns, 49 turns per variant), books-v5,
rules-v4, **one repetition**, code at e21d1e4 (the later demo fixes for
duplicate sentences and source/limit notes were not in this run). Run $1.00,
judge about $0.06; 147 turns scored, 0 judge errors.

| Variant | Task completion | Tokens per turn | Median latency |
|---|---:|---:|---:|
| sa_rag | 0.163 | 6,004 | 8.3 s |
| ma_rag | 0.184 | 8,540 | 13.2 s |
| hybrid_rag | 0.286 | 6,337 | 8.4 s |

- H1 (hybrid − MA) +10.20 points [2.13; 20.00], formally met. H2 (token
  reduction 0.258, latency) not met.
- Routing: 22 turns sent to MA, 26 to SA. No case got a needs-MA label, so
  routing accuracy and the oracle row say nothing here.

How to read this honestly:

- The fix lifted all three variants from about 0.11 to 0.16–0.29, still below
  earlier held-out sets (about 0.28–0.35).
- Hybrid only picks SA or MA, yet it scored above both. With one repetition
  this gap is mostly run-to-run noise (each variant is a separate live run);
  it is not evidence that hybrid beats MA.
- Not blind: the r2 answers and gold facts of about 10 failing cases were read
  while finding the bug.
