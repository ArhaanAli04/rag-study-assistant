# Judge calibration — faith-v2 vs faith-v2 — 2026-12-13

Same 20 answers and reference labels (Claude (claude-opus-5-5), blind; disagreements adjudicated by the owner); relevance prompt unchanged. **faith-v2's agreement is optimistic: its rules were written after reading this set's disagreements, so it was tuned on the data it is scored on.** The full run is its first unseen test.

| Dimension | Judge vs judge faith-v2 → faith-v2 | Judge vs reference faith-v2 → faith-v2 (agreement / κ) | Trusted |
|---|---|---|---|
| faithfulness | 1.00 → 0.95 | 1.00 / 1.00 → 0.85 / 0.68 | yes → yes |
| relevance | 1.00 → 1.00 | 1.00 / 1.00 → 0.80 / -0.07 | yes → no |
| citations | 1.00 → 0.95 | 1.00 / 1.00 → 0.90 / 0.78 | yes → yes |

## Labels faith-v2 changed (judge / replica)

| Id | Dimension | Reference | faith-v2 | faith-v2 |
|---|---|---|---|---|
| g-017 | faithfulness | not_in_context | not_in_context / not_in_context | supported / not_in_context |
| g-017 | relevance | partial | partial / partial | full / full |
| g-017 | citations | some_wrong | some_wrong / some_wrong | correct / some_wrong |
| g-038 | faithfulness | supported | supported / supported | no_claims / no_claims |
| g-038 | relevance | full | full / full | refusal / refusal |
| g-038 | citations | correct | correct / correct | none / none |
| n-02 | faithfulness | no_claims | no_claims / no_claims | not_in_context / not_in_context |
| n-02 | relevance | refusal | refusal / refusal | full / full |
| n-04 | relevance | refusal | refusal / refusal | full / full |

## faith-v2 disagrees with an adjudicated supported / correct label

| Id | Dimension | Judge / replica |
|---|---|---|
| g-038 | faithfulness | no_claims / no_claims |
| g-038 | citations | none / none |
