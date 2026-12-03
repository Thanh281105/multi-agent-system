# Round 5 (2026-12-03/04): question understanding, router and knowledge base

Branch `round5-question-understanding`. Same model (`gpt-5.4-nano`), judge,
pass criteria (H1–H3) and analysis code as round 4
(`../hybrid-20261202/`, `docs/preregistration-hybrid-routing-20261202.md`).
No human grader was used.

## What changed in the system

| Area | Change | Commit |
| --- | --- | --- |
| Knowledge base | books-v3: 101 sources, `exact_work` for 104/200 titles (was 20) | 8427b88 |
| Question understanding | fuzzy title matching (accents, filler segments, one typo) | 6f67586, 2585451 |
| Question understanding | follow-ups such as "trong đám đó" use the books already shown | bc02221, 11a2c57 |
| Question understanding | shopper catalogue also matches accent-free and misspelt titles | b54105e |
| Router | rules-v2: only a comparison of ≥2 named books goes to MA | cca185c |
| Knowledge retrieval | with >64 sources, search every source instead of failing | a55a7c7 |
| Evaluation | benchmark tenant fixed to `default` | 9c24217 |

### Bug found in every earlier hybrid benchmark

Before 9c24217 the hybrid benchmark ran as tenant `evaluation`, but knowledge
documents are readable only by tenant `default`. Retrieval therefore returned
nothing in round 4, including its "with vs. without retrieval" run. Measured
directly (`retrieval_eval.py`, `results/retrieval.json`): tenant `default`
finds the right source for 208/208 questions, tenant `evaluation` for 0/208.
The round-4 conclusion "retrieval made no difference" is a consequence of
this bug, not a measurement of retrieval.

### Why rules-v2

Round-4 outcome labels showed that MA beat SA on very few turns, and the
difference between the two paths was about the size of the difference between
two runs of the same setup. Sending 45% of turns to MA bought nothing, so
rules-v2 keeps SA by default and sends only named comparisons to MA (about 9%
of turns).

## Runs

| Run | Cases | Clean held-out? | Variants | Cost (run) |
| --- | --- | --- | --- | ---: |
| `test-rerun` | round-4 test set, 92 conversations | no: seen in round 4 | sa, ma, hybrid | $8.07 |
| `heldout` | new set `heldout-cases.json`, 82 conversations, 98 graded turns | yes, except 4 cases seen in a smoke run (ho_033, ho_043, ho_053, ho_065) | sa, ma, hybrid, hybrid without retrieval | $7.31 |
| `heldout-after-fix` | same new set | **no**: the two pipeline bugs below were found by reading `heldout` failures | same 4 | $8.55 |

Each variant ran every conversation 5 times. Raw observations, judge journals
and calibration files are in `results/<run>/raw/`.

The `heldout` run exposed two bugs that hit every variant equally:

1. With 101 sources the knowledge planner refused to list them all
   (`knowledge_model_catalog_too_large`), so knowledge reads failed.
2. In shopper mode the catalogue lookup used plain substring matching, so the
   fuzzy title matching above never applied (`catalog_entity_not_found`).

Both were fixed (a55a7c7, b54105e) and the same set was run again as
`heldout-after-fix`. Because the fixes were chosen after seeing that set's
failures, `heldout-after-fix` is not an unbiased estimate.

## Results

Task completion (share of graded turns, 490 per variant on the held-out set,
525 on the test set):

| Run | SA | MA | Hybrid | Hybrid without retrieval |
| --- | ---: | ---: | ---: | ---: |
| round 4 (for reference) | 0.229 | 0.259 | 0.246 | 0.250 (retrieval was empty) |
| `test-rerun` | 0.297 | 0.301 | 0.299 | – |
| `heldout` | 0.198 | 0.202 | 0.196 | 0.157 |
| `heldout-after-fix` | 0.269 | 0.255 | 0.257 | 0.186 |

Pass criteria (fixed in round 4, unchanged):

| Run | H1: Hybrid − MA, lower CI bound > −3 pp | H2: ≥30% fewer tokens and faster than MA | H3: routing quality |
| --- | --- | --- | --- |
| `test-rerun` | −0.19 [−3.30; 2.83] → not met | 20.9% fewer, faster → not met | descriptive only (6 needs-MA turns) |
| `heldout` | −0.61 [−3.76; 2.38] → not met | 17.5% fewer, faster → not met | descriptive only (2 needs-MA turns) |
| `heldout-after-fix` | +0.20 [−2.71; 3.02] → met | 17.9% fewer, faster → not met | descriptive only (4 needs-MA turns) |

Other measurements:

- **Retrieval now helps.** Hybrid with vs. without retrieval: +3.88 pp
  [0.22; 8.00] on `heldout`, +7.14 pp [2.15; 12.50] on `heldout-after-fix`.
  Both intervals exclude zero.
- **Unscoped retrieval** (question names the book, no source pre-selected,
  `results/retrieval-unscoped.json`): right source in 88.0% of 208 questions,
  95.2% for books added in v3. Scoped retrieval: 100%.
- **Question understanding.** After the two fixes, Hybrid answered 284 of 505
  turns instead of 214, and asked back on 113 instead of 164. "Single lookup"
  questions went from 0.17 to 0.53 task completion.
- **The 30% token target (H2) cannot be reached on this task.** Even always-SA
  uses only 19.6% fewer tokens than always-MA on `heldout-after-fix` (4,108 vs.
  5,112 per turn), so no router can save 30%.
- **MA is not better than SA.** MA − SA: +0.41 pp [−1.88; 2.60] on `heldout`,
  −1.43 pp [−4.30; 1.70] on `heldout-after-fix`. A perfect router (oracle)
  would gain at most 0.8–2.5 pp over always-SA.
- **Judge calibration now passes.** Disagreement with the gpt-5.4-nano
  reference: 6.7% (`heldout`), 11.7% (`heldout-after-fix`), 23.3%
  (`test-rerun`); with gpt-5.4-mini: 10.0%, 20.0%, 16.7%; with the
  number-matching rule: 20.5%, 23.8%, 22.9%. Threshold 25%. In round 4 it
  was 30% and failed.

## Honesty notes

- The new held-out set and its answer keys were written by an AI assistant
  from the catalogue and the knowledge base (`authoring-notes.md`); no person
  checked them.
- Only `heldout` is a held-out measurement, and it still contains 4 cases
  seen in the smoke run. `test-rerun` and `heldout-after-fix` were seen
  during development.
- H3 cannot be tested: 2–6 turns per set need MA, too few for the planned
  analysis.
- Total API spend for round 5: about $27 of the $40 allowed (runs, judging,
  calibration and retrieval checks).
