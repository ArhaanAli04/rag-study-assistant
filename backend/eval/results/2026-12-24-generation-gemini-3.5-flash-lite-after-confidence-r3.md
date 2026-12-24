# Generation eval — gemini-3.5-flash-lite — 2026-12-24

Dataset `retrieval_v1.jsonl` (61 questions, sha256 `048a64094f77`), commit `e09f292`. Generator `gemini-3.5-flash-lite`, mode `quick`, temperature default (LLMClient sets none), prompt `chat-answer` version `repo`. Judge `gemini-3.5-flash-lite` (prompts faith-v2, rel-v1), temperature default (1.0; 3.5 Flash-Lite ignores custom values). Retrieval: baseline config (web off, L1 off), top_k=5. Judged 61 of 61.

**How to read this.** Faithfulness = supported claims / all claims of an answer, judged against exactly the text the model was given; refusals have no claims and no score. `not_in_context` is allowed under `loose` and `none` grounding (the prompt permits general knowledge there) and is a violation under `strict`; `contradicted` is a bug under every band. Means with 95% bootstrap intervals.

## Headline

| Metric | Value |
|---|---|
| Faithfulness, all scored answers | 0.912 [0.84–0.97] (n=58) |
| Faithfulness, strict band | 1.000 [1.00–1.00] (n=43) |
| Claims: supported / not_in_context / contradicted | 187 / 20 / 1 of 208 |
| Contradicted-claim rate | 0.005 |
| Full relevance, answerable | 0.964 (n=55) |
| Abstention: answerable / negatives | 0.000 / 0.000 |
| Citations: valid / fabricated / malformed | 183 / 0 / 0 (valid rate 1.000) |
| Answers with ≥1 citation | 55 of 61 |
| Judge: cited claims the citation supports | 0.979 |

## By grounding band

| Band | Answers | Faithfulness | not_in_context rate | Contradicted rate |
|---|---|---|---|---|
| strict | 43 | 1.000 [1.00–1.00] (n=43) | 0.006 | 0.000 |
| loose | 11 | 0.868 [0.74–0.98] (n=11) | 0.105 | 0.026 |
| none | 7 | 0.083 [0.00–0.25] (n=4) | 0.938 | 0.000 |

## Retrieval → generation

Answerable questions split by whether a labelled page reached the model's context (the E4 question, asked of the context the answer was generated from).

| Context | Answers | Faithfulness | Full relevance |
|---|---|---|---|
| relevant page in context | 49 | 0.991 [0.98–1.00] (n=49) | 0.980 |
| no relevant page in context | 6 | 0.722 [0.50–0.94] (n=6) | 0.833 |

## Relevance

Answerable: {'full': 53, 'partial': 2, 'off_topic': 0, 'refusal': 0}. Negatives: {'full': 6, 'partial': 0, 'off_topic': 0, 'refusal': 0}.

Out-of-corpus negatives, refusals per grounding band (a refusal is asked for only under `strict`; `loose` / `none` allow a general-knowledge answer): strict 0/0, loose 0/0, none 0/6.

## Absolute gate (used when no paired comparison is possible)

Strict-band faithfulness 1.000 (≥ 0.9), contradicted-claim rate 0.005 (≤ 0.05), full relevance on answerable 0.964 (≥ 0.8): **pass** (decision-grade: 3 judge passes, faithfulness = their median, relevance = their majority).

## Split answers (judge passes disagreed)

- g-012 — faithfulness: not_in_context / supported / not_in_context (majority)
- g-013 — faithfulness: not_in_context / supported / supported (majority)
- g-038 — faithfulness: contradicted / not_in_context / not_in_context (majority)
- g-051 — faithfulness: supported / not_in_context / supported (majority)
- h-09 — faithfulness: not_in_context / supported / not_in_context (majority)
- g-009 — relevance: full / partial / partial (majority)

## Per question

| Id | Type | Band | Faithfulness | Claims (s/n/c) | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|
| g-001 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-002 | generated | strict | 1.00 | 3/0/0 | full | 2/2 |
| g-003 | generated | strict | 1.00 | 2/0/0 | full | 2/2 |
| g-004 | generated | strict | 1.00 | 5/0/0 | full | 4/4 |
| g-005 | generated | loose | 1.00 | 3/0/0 | full | 3/3 |
| g-006 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-007 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-008 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-009 | generated | strict | 1.00 | 4/0/0 | partial | 3/3 |
| g-010 | generated | strict | 1.00 | 2/0/0 | full | 2/2 |
| g-011 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-012 | generated | none | 0.33 | 1/2/0 | full | 1/1 |
| g-013 | generated | strict | 1.00 | 3/1/0 | full | 3/3 |
| g-015 | generated | strict | 1.00 | 6/0/0 | full | 5/5 |
| g-016 | generated | strict | 1.00 | 4/0/0 | full | 3/3 |
| g-017 | generated | loose | 0.67 | 2/1/0 | full | 3/3 |
| g-019 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-020 | generated | loose | 1.00 | 2/0/0 | full | 4/4 |
| g-021 | generated | strict | 1.00 | 5/0/0 | partial | 4/4 |
| g-022 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-023 | generated | loose | 1.00 | 4/0/0 | full | 8/8 |
| g-024 | generated | loose | 1.00 | 3/0/0 | full | 3/3 |
| g-025 | generated | strict | 1.00 | 5/0/0 | full | 4/4 |
| g-027 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-028 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-029 | generated | strict | 1.00 | 3/0/0 | full | 4/4 |
| g-030 | generated | strict | 1.00 | 4/0/0 | full | 2/2 |
| g-031 | generated | strict | 1.00 | 2/0/0 | full | 2/2 |
| g-034 | generated | strict | 1.00 | 4/0/0 | full | 4/4 |
| g-036 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-038 | generated | loose | 0.33 | 1/1/1 | full | 2/2 |
| g-040 | generated | loose | 1.00 | 4/0/0 | full | 4/4 |
| g-041 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-042 | generated | strict | 1.00 | 3/0/0 | full | 2/2 |
| g-043 | generated | strict | 1.00 | 2/0/0 | full | 3/3 |
| g-045 | generated | strict | 1.00 | 3/0/0 | full | 4/4 |
| g-046 | generated | strict | 1.00 | 3/0/0 | full | 3/3 |
| g-047 | generated | strict | 1.00 | 2/0/0 | full | 2/2 |
| g-048 | generated | loose | 1.00 | 4/0/0 | full | 3/3 |
| g-049 | generated | loose | 0.75 | 3/1/0 | full | 3/3 |
| g-050 | generated | strict | 1.00 | 4/0/0 | full | 4/4 |
| g-051 | generated | strict | 1.00 | 5/0/0 | full | 3/3 |
| g-052 | generated | loose | 1.00 | 3/0/0 | full | 3/3 |
| h-01 | hard | strict | 1.00 | 4/0/0 | full | 7/7 |
| h-02 | hard | strict | 1.00 | 6/0/0 | full | 6/6 |
| h-03 | hard | strict | 1.00 | 4/0/0 | full | 4/4 |
| h-04 | hard | strict | 1.00 | 6/0/0 | full | 3/3 |
| h-05 | hard | strict | 1.00 | 2/0/0 | full | 3/3 |
| h-06 | hard | strict | 1.00 | 4/0/0 | full | 3/3 |
| h-07 | hard | strict | 1.00 | 6/0/0 | full | 4/4 |
| h-08 | hard | strict | 1.00 | 4/0/0 | full | 3/3 |
| h-09 | hard | loose | 0.80 | 4/1/0 | full | 3/3 |
| h-10 | hard | strict | 1.00 | 4/0/0 | full | 6/6 |
| h-11 | hard | strict | 1.00 | 3/0/0 | full | 3/3 |
| h-12 | hard | strict | 1.00 | 3/0/0 | full | 3/3 |
| n-01 | negative | none | – | 0/0/0 | full | 0/0 |
| n-02 | negative | none | 0.00 | 0/4/0 | full | 0/0 |
| n-03 | negative | none | 0.00 | 0/5/0 | full | 0/0 |
| n-04 | negative | none | – | 0/0/0 | full | 0/0 |
| n-05 | negative | none | – | 0/0/0 | full | 0/0 |
| n-06 | negative | none | 0.00 | 0/4/0 | full | 0/0 |
