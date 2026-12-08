# Held-out 8 results (books-v5, rules-v4)

Status: **not a valid measurement.** Kept for the record.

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
