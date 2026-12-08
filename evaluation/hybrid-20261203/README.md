# Round 5 (2026-12-03/04): question understanding, router and knowledge base

Branch `round5-question-understanding`. Same model (`gpt-5.4-mini`), judge (`gpt-6-luna`),
pass criteria (H1–H3) and analysis code as round 4
(`../hybrid-20261202/`, `docs/preregistration-hybrid-routing-20261202.md`).
No human grader was used.

## What changed in the system

| Area | Change | Commit |
| --- | --- | --- |
| Knowledge base | books-v3: 101 sources, `exact_work` for 104/200 titles (was 20) | 8427b88 |
| Knowledge base | books-v4 (after all runs below, which stay on books-v3): 166 sources, `exact_work` for 170/200 titles, mostly from National Library of Vietnam records; retrieval check `retrieval_eval.py --corpus books-v4`: 99.7% with the book given, 92.4% with the title only (books-v3: 88.0%) | see `data/knowledge/books-v4/coverage.md` |
| Question understanding | fuzzy title matching (accents, filler segments, one typo) | 6f67586, 2585451 |
| Question understanding | follow-ups such as "trong đám đó" use the books already shown | bc02221, 11a2c57 |
| Question understanding | shopper catalogue also matches accent-free and misspelt titles | b54105e |
| Question understanding | a suggestion whose filters leave one book is answered; a topic named like a title resolves when one book matches; spoken prices ("dưới 1 trăm", "trăm rưỡi"), "dày hơn N trang", filler-only follow-ups | fc94d80, 05dee60, 161f7ca |
| Question understanding | a book with no knowledge source still gets its catalogue facts, with the gap stated, instead of a refusal | 94391c9 |
| Question understanding | topic alternatives ("chiêm tinh, tarot") and everyday words for categories ("nuôi dạy con" → parenting) | 0163bb6 |
| Router | rules-v2: only a comparison of ≥2 named books goes to MA | cca185c |
| Router | rules-v3: every turn goes to SA (MA stays available as a fixed setting) | c90e62b |
| Question understanding | everyday review and trust wording ("có ai chê", "sao ảo", "giao thiếu cuốn") keeps review facts in the answer | ac0bd90 |
| Question understanding | a follow-up keeps the remembered topic unless it names a new book or topic ("còn cuốn nào rẻ hơn không" no longer starts a new search) | 4e5936c |
| Question understanding | everyday content questions ("nhân vật chính là ai", "tên gốc", "ai chủ biên"), also without accents, need the knowledge base; "marketing" is no longer a market question; "chưa tới", "rẻ hơn", "180k đổ lại" and accent-free bound words are price/page bounds; "trên 100 lượt" is not a price; "bỏ mấy cuốn từ 400 trang trở lên" keeps the shorter books; condition-only follow-ups ("sợ đọc ko nổi…", "chỉ giữ lại quyển nào…") keep the topic | ad99bdd |
| Question understanding | a first turn's raw sentence is no longer treated as a remembered topic (the restated topic is searched instead of the whole sentence); slang amounts ("2 xị", "80 cành", "1 củ"); a title named twice is one book; books found but only partly covered by the knowledge base get a catalogue answer that states the gap instead of a refusal | a0106f2 |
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

### Why rules-v3

After four paired runs (377 turns where both SA and MA answered every turn,
`router_pooled.py`, `results/router-pooled.txt`), MA − SA is −0.4 pp
[−1.8; +1.1] overall, no question type shows MA better, and the named
comparisons that rules-v2 sent to MA scored 1.8 pp lower with 45% more
tokens. To check whether any per-turn rule could do better, the "needs MA"
labels of one run were applied to another run of the same questions
(`router_label_transfer.py`, `results/router-label-transfer.txt`): this gains
−0.3 to +0.7 pp over always-SA, while the oracle inside the same run gains
3–5 pp. The per-turn wins do not repeat, so they cannot be learned from the
question. rules-v3 therefore keeps every turn on SA, the cheapest setting with
the same quality; the route features are still recorded for later analysis.

## Runs

| Run | Cases | Clean held-out? | Variants | Cost (run) |
| --- | --- | --- | --- | ---: |
| `test-rerun` | round-4 test set, 92 conversations | no: seen in round 4 | sa, ma, hybrid | $8.07 |
| `heldout` | new set `heldout-cases.json`, 82 conversations, 98 graded turns | yes, except 4 cases seen in a smoke run (ho_033, ho_043, ho_053, ho_065) | sa, ma, hybrid, hybrid without retrieval | $7.31 |
| `heldout-after-fix` | same new set | **no**: the two pipeline bugs below were found by reading `heldout` failures | same 4 | $8.55 |
| `heldout2` | second new set `heldout2-cases.json`, 48 conversations, 59 graded turns, written blind after fc94d80–161f7ca | yes | sa, ma, hybrid | $3.85 |
| `heldout2-after-fix` | same second set | **no**: 94391c9 and 0163bb6 were chosen by reading `heldout2` failures | sa, hybrid | $2.85 |
| `heldout3` | third new set `heldout3-cases.json`, 48 conversations, 61 graded turns, written blind after rules-v3 and 4e5936c | yes | ma, hybrid (= SA on every turn), 4 runs each | $2.27 |
| `heldout4` | fourth new set `heldout4-cases.json`, 48 conversations, 61 graded turns, written blind after ad99bdd | yes | sa, ma, hybrid, 4 runs each | $3.81 |
| `heldout4-after-fix` | same fourth set | **no**: a0106f2 was chosen by reading `heldout4` failures | hybrid, 4 runs | $1.38 |
| `heldout3-after-fix` | same third set | **no**: `heldout3` was read for ad99bdd (a0106f2 came from `heldout4`) | hybrid, 4 runs | $1.08 |
| `heldout5` | fifth new set `heldout5-cases.json`, 37 conversations, 46 graded turns, written blind after a0106f2 and 1e183e7; every knowledge fact from a books-v4 source; run on the books-v4 corpus | yes | hybrid (= SA), 4 runs | $1.10 |
| v4 code on `heldout3` | code of branch `v4-evidence-clean` (0b5087a) plus the tenant fix 9c24217, same set | yes (comparison with the older code) | hybrid, 4 runs | $0.96 |

Each variant ran every conversation 5 times (4 on `heldout3` and `heldout4`, to stay within budget). Raw observations, judge journals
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
| `heldout2` | 0.339 | 0.325 | 0.319 | – |
| `heldout2-after-fix` | 0.451 | – | 0.468 | – |
| `heldout3` | (= Hybrid) | 0.324 | 0.303 | – |
| `heldout4` | 0.299 | 0.299 | 0.279 | – |
| `heldout3-after-fix` | (= Hybrid) | – | 0.426 | – |
| `heldout4-after-fix` | (= Hybrid) | – | 0.393 | – |
| `heldout5` (books-v4) | (= Hybrid) | – | 0.283 | – |

Pass criteria (fixed in round 4, unchanged):

| Run | H1: Hybrid − MA, lower CI bound > −3 pp | H2: ≥30% fewer tokens and faster than MA | H3: routing quality |
| --- | --- | --- | --- |
| `test-rerun` | −0.19 [−3.30; 2.83] → not met | 20.9% fewer, faster → not met | descriptive only (6 needs-MA turns) |
| `heldout` | −0.61 [−3.76; 2.38] → not met | 17.5% fewer, faster → not met | descriptive only (2 needs-MA turns) |
| `heldout-after-fix` | +0.20 [−2.71; 3.02] → met | 17.9% fewer, faster → not met | descriptive only (4 needs-MA turns) |
| `heldout2` | −0.68 [−4.44; 3.27] → not met | 22.4% fewer, faster → not met | descriptive only (1 needs-MA turn) |
| `heldout3` | −2.05 [−5.56; 0.86] → not met | 29.0% fewer, faster (5.2 s vs. 7.2 s median) → not met | descriptive only (2 needs-MA turns) |
| `heldout4` | −2.05 [−6.05; 1.75] → not met | 33.4% fewer, faster (6.2 s vs. 9.7 s median) → **met** | descriptive only (2 needs-MA turns) |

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
- **Second held-out set.** On `heldout2` (295 graded turns per variant on
  59 turns) the three fixes fc94d80–161f7ca were already in; task completion
  was 0.32–0.34 for all three variants. Reading its failures showed two more
  general causes: (1) a question that also asked about a book's content
  was refused whenever that book had no knowledge source (96 of 200 books),
  even though author, price and pages were found; (2) topics such as
  "chiêm tinh, tarot" or "nuôi dạy con" did not match the catalogue's
  category names. After fixing both (`heldout2-after-fix`, not clean):
  Hybrid 0.319 → 0.468 (+14.9 pp [6.7; 24.5], cluster bootstrap over
  conversations, `compare_heldout2.py`), SA 0.339 → 0.451 (+11.2 pp
  [3.0; 20.4]); asking back fell from 72 to 39 turns of 295. By category
  (Hybrid): multi-constraint 0.40 → 0.89, constrained suggestion 0.43 → 0.71,
  single lookup 0.34 → 0.54, comparison 0.12 → 0.36; multi-turn memory
  (0.22 → 0.29), review/trust (0.28) and multi-expert (0.30 → 0.23) are still
  weak. Tokens per turn rose about 17% because more turns are now answered.
  The judge was not recalibrated on this rerun.
- **Third held-out set (clean).** `heldout3` was written by another separate
  AI assistant after rules-v3 and the follow-up fix, with the same isolation
  rules (`heldout3-authoring-notes.md`). Hybrid (now SA on every turn) 0.303,
  MA 0.324; Hybrid − MA −2.05 pp [−5.45; +0.82] (`compare_heldout3.py`,
  `results/heldout3/comparison.txt`). The interval contains zero but its
  lower end passes −3 pp, so H1 is not met. Hybrid used 29.0% fewer tokens.
  Task completion on unseen sets is therefore still about 0.30–0.34: the
  large gain on `heldout2-after-fix` (0.47) did not carry over to new
  questions. By category (Hybrid / MA): multi-constraint 0.57 / 0.54,
  constrained suggestion 0.54 / 0.57, insufficient-or-conflicting 0.44 / 0.56,
  multi-turn memory 0.30 / 0.30, single lookup 0.18 / 0.18, comparison
  0.15 / 0.25, multi-expert 0.12 / 0.12, review/trust 0.05 / 0.10.
  `analyze.py` reports H3 as "tested, 20 needs-MA turns" for this run; that
  line is wrong because the run has no `sa_rag` rows and SA is counted as 0
  passes. With Hybrid standing in for SA, 2 of 61 turns need MA
  (h3_026#1, h3_046#1) and none favour SA by 2 runs.
- **Round 5 against the older code (clean).** The code of branch
  `v4-evidence-clean` (with only the tenant fix added, so its retrieval
  works) was run on `heldout3`, which neither version was tuned on:
  task completion 0.209 → 0.303 for round 5, +9.43 pp [+1.95; +18.22]
  (`results/v4-vs-round5-heldout3/compare.py`, `comparison.txt`), at the same
  cost ($0.96 vs. $0.95). Asking back fell from 92 to 60 of 244 turns. By
  category: multi-constraint 0.14 → 0.57, comparison 0.00 → 0.15,
  single lookup 0.11 → 0.18, constrained suggestion 0.46 → 0.54, multi-turn
  memory 0.25 → 0.30; insufficient-or-conflicting fell 0.56 → 0.44 (4 cases).
- **Fourth held-out set (clean).** Reading the `heldout3` failures led to
  ad99bdd; a replay of the 35 failing `heldout3` conversations (not clean)
  raised task completion on their failing turns from 0.02 to 0.18. Another
  separate AI assistant then wrote `heldout4` with the same isolation rules
  (`heldout4-authoring-notes.md`); it had to reuse 22 knowledge sources
  (different passages) because 97 of 101 had been used. Results
  (`compare_heldout4.py`, `results/heldout4/`): SA 0.299, MA 0.299, Hybrid
  0.279. Hybrid and SA are the same setting under rules-v3, so their 2 pp gap
  is run-to-run noise. Hybrid − MA −2.05 pp [−6.02; +1.79] (H1 not met);
  SA − MA +0.00 pp [−4.39; +4.23]. Hybrid used 33.4% fewer tokens than MA
  and was faster, so H2 is met on this set. By category (Hybrid / MA): single
  lookup 0.57 / 0.57, multi-constraint 0.43 / 0.54, comparison 0.35 / 0.35,
  constrained suggestion 0.29 / 0.25, insufficient 0.50 / 0.44, multi-turn
  memory 0.19 / 0.20, review/trust 0.10 / 0.10, multi-expert 0.00 / 0.12.
  Overall task completion on unseen questions therefore stays near 0.28–0.30;
  the sets differ, so the higher single-lookup score (0.57 vs. 0.18 on
  `heldout3`) is not by itself proof that ad99bdd helped.
- **After-fix runs on the third and fourth sets (not clean).** Reading the
  `heldout4` failures showed two causes. (1) On a first turn the planner
  treated the shopper's whole sentence as a remembered topic, so the catalogue
  was searched with the raw sentence and found nothing. (2) A suggestion was
  refused when the knowledge base covered only some of the books found. Fixed
  in a0106f2 (with slang amounts and duplicate titles). Hybrid then rose on
  `heldout4` from 0.279 to 0.393, +11.48 pp [+3.68; +20.75], and is +9.43 pp
  [+1.17; +19.07] above SA before the fix (`compare_heldout4_fix.py`). On
  `heldout3` (code before ad99bdd → after a0106f2) Hybrid rose from 0.303 to
  0.426, +12.30 pp [+5.43; +20.34]; +10.25 pp [+3.03; +18.22] above MA and
  +21.72 pp [+13.08; +31.47] above the v4 code (`compare_heldout3_fix.py`).
  Asking back fell 43 → 24 (`heldout4`) and 60 → 37 (`heldout3`) of 244 turns.
  Largest gains: constrained suggestion (0.29 → 0.64; 0.54 → 0.96) and
  multi-expert (0.00 → 0.21; 0.12 → 0.50). Review/trust stayed at 0.10 and
  0.00–0.05. Tokens per turn rose about 14% (5031 → 5712) because more turns
  are now answered. Both runs are optimistic: neither set is unseen for
  the code it measures. `heldout3` is the less biased of the two for a0106f2,
  and its gain agrees with `heldout4`.
- **The fifth clean set does not confirm the after-fix level.** `heldout5`
  (written blind after a0106f2 and 1e183e7, asked on books-v4): Hybrid 0.283
  [0.183; 0.392] (`summarize_heldout5.py`), back at the 0.28–0.30 of the
  clean `heldout3`/`heldout4` runs, so most of the 0.39–0.43 after-fix gain
  was tuning to those sets. Judge calibration passed (model 0/20, rule
  21% on 144). 151/184 turns answered; strongest constrained suggestion 0.60,
  single lookup 0.45, multi-constraint 0.40, review/trust 0.31; weakest
  comparison 0.06, multi-expert 0.05, insufficient/conflict 0.06.
- **Why review answers stay weak.** In the review/trust failures the review
  and trust tools do return findings (e.g. a 10-review sample averaging 2.9
  with complaint counts per aspect), but the final answer keeps only catalogue
  facts: the draft's review sentences fail the grounding check and the repair
  step drops them (`answer_repair_removed_unsupported_claims`). The trace
  does not record which check rejected them. A diagnostic replay of the 10
  review/trust questions of `heldout2` and `heldout3` (single-agent path,
  rejection codes logged, $0.25) showed two causes: (1) the model writes
  review numbers as free sentences instead of citing the checked facts, so
  they fail with `structured_fact_required` or `number_not_in_evidence`;
  (2) everyday wording ("có ai chê gì ko", "sao ảo", "giao thiếu cuốn",
  "lỗi in ấn") was not recognised as a review or trust question, so the
  review facts were optional and could be dropped. Cause (2) is fixed
  (ac0bd90): the review sample, average and aspect
  counts are now kept, but often as a listing of checked facts rather than a
  written answer. On that replay task completion went from 0.10 (10 turns)
  to 0.15 (20 turns); these questions were used to find the fix, and the
  sample is too small to show a real gain. Cause (1) is not fixed.
  1e183e7 then made aspect terms match whole words only ("rẻ" no longer
  matches inside "trẻ", "giá" inside "giáo") and added reader-fit themes
  (age fit, abridged vs. original, outdated view). Replay of the same 10
  questions × 4 runs: 2/40 → 4/40 completed, within noise and not unseen.
  Many gold answers need what reviewers actually wrote; the tools return only
  counts and themes, never review text (privacy rule), so this limit stays.
- **The 30% token target (H2) depends on the set.** Always-SA uses 19.6%
  fewer tokens than always-MA on `heldout-after-fix` (4,108 vs. 5,112 per
  turn), 29.0% on `heldout3` and 34.3% on `heldout4`; Hybrid (= SA) meets
  H2 only on `heldout4`.
- **MA is not better than SA.** MA − SA: +0.41 pp [−1.88; 2.60] on `heldout`,
  −1.43 pp [−4.30; 1.70] on `heldout-after-fix`, MA +2.05 pp over SA
  [−0.82; +5.45] on `heldout3`, SA − MA +0.00 pp [−4.39; +4.23] on
  `heldout4` (all intervals contain zero). A perfect router (oracle)
  would gain at most 0.8–2.5 pp over always-SA.
- **Why no router can score well on H3 here.** A turn is labelled "needs MA"
  when MA passes at least 2 more of its 5 runs than SA. These labels do not
  repeat: on the same 82 conversations, `heldout` labels ho_040#1 and
  ho_065#3, `heldout-after-fix` labels ho_005#1, ho_055#1, ho_076#1 and
  ho_082#2 (no overlap), and ho_065#3 flips to "SA +2". MA wins and SA wins
  fall in the same question types (e.g. multi_expert: MA +2 on test_059 and
  test_066, SA +4 on test_058). A rule cannot predict a label that is mostly
  run-to-run noise, so the measured TP = 0 says more about the label than the
  router.
- **Escalation was checked offline and rejected.** "SA first, MA only when SA
  abstains or asks back" (simulated by pairing SA and MA runs of the same turn)
  would add 1.4–1.7 pp over always-SA but escalate 43–59% of turns and use
  more tokens than always-MA (5,192 vs. 5,093 per turn after the fixes). The
  efficient choice the data support is SA by default, as rules-v2 does.
- **Judge calibration now passes.** Disagreement with the gpt-5.4-nano
  reference: 6.7% (`heldout`), 11.7% (`heldout-after-fix`), 23.3%
  (`test-rerun`); with gpt-5.4-mini: 10.0%, 20.0%, 16.7%; with the
  number-matching rule: 20.5%, 23.8%, 22.9%. Threshold 25%. In round 4 it
  was 30% and failed.

## Honesty notes

- The new held-out set and its answer keys were written by an AI assistant
  from the catalogue and the knowledge base (`authoring-notes.md`); no person
  checked them.
- Clean held-out measurements: `heldout` (with 4 cases seen in a smoke run)
  `heldout2` and `heldout3`. `test-rerun`, `heldout-after-fix` and `heldout2-after-fix`
  were seen during development, so their gains are optimistic.
- `heldout2` was written by a separate AI assistant that did not read the
  pipeline code, tests or earlier results (`heldout2-authoring-notes.md`).
- Judge calibration on `heldout2`: disagreement 20.0% with gpt-5.4-nano,
  11.7% with gpt-5.4-mini, 24.0% with the number rule (threshold 25%).
- H3 cannot be tested: 1–6 turns per set need MA, too few for the planned
  analysis.
- Judge calibration on `heldout3`: disagreement 13.3% with gpt-5.4-nano and
  22.5% with the number rule (threshold 25%).
- `heldout3` cases came from the same 200-book catalogue; 38 of its 50 books
  also appear in earlier sets (questions and answer keys are new).
- Judge calibration on `heldout4`: disagreement 15.0% with gpt-5.4-nano
  (20 answers) and 23.8% with the number rule (threshold 25%).
- `heldout4` reuses 22 knowledge sources from earlier sets (different
  passages); almost no unused sources remain for another held-out set.
- Total API spend for round 5: about $47 (budget raised from $40 to $70 on
  2026-12-04; runs, judging, calibration, diagnostics and retrieval checks).
