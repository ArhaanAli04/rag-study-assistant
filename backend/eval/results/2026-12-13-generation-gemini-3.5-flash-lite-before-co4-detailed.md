# Generation eval — gemini-3.5-flash-lite — 2026-12-13

Dataset `retrieval_v1.jsonl` (5 questions, sha256 `048a64094f77`), commit `4b1a108` (app/ or eval/ had uncommitted changes). Generator `gemini-3.5-flash-lite`, mode `detailed`, temperature default (LLMClient sets none). Judge `gemini-3.5-flash-lite` (prompts faith-v2, rel-v1), temperature default (1.0; 3.5 Flash-Lite ignores custom values). Retrieval: baseline config (web off, L1 off), top_k=5. Judged 5 of 5.

**How to read this.** Faithfulness = supported claims / all claims of an answer, judged against exactly the text the model was given; refusals have no claims and no score. `not_in_context` is allowed under `loose` and `none` grounding (the prompt permits general knowledge there) and is a violation under `strict`; `contradicted` is a bug under every band. Means with 95% bootstrap intervals.

## Headline

| Metric | Value |
|---|---|
| Faithfulness, all scored answers | 0.791 [0.58–1.00] (n=4) |
| Faithfulness, strict band | 1.000 [1.00–1.00] (n=1) |
| Claims: supported / not_in_context / contradicted | 40 / 13 / 0 of 53 |
| Contradicted-claim rate | 0.000 |
| Full relevance, answerable | 1.000 (n=4) |
| Abstention: answerable / negatives | 0.000 / 0.000 |
| Citations: valid / fabricated / malformed | 48 / 0 / 0 (valid rate 1.000) |
| Answers with ≥1 citation | 4 of 5 |
| Judge: cited claims the citation supports | 1.000 |

## By grounding band

| Band | Answers | Faithfulness | not_in_context rate | Contradicted rate |
|---|---|---|---|---|
| strict | 1 | 1.000 [1.00–1.00] (n=1) | 0.000 | 0.000 |
| loose | 4 | 0.721 [0.58–1.00] (n=3) | 0.295 | 0.000 |
| none | 0 | – | – | – |

## Retrieval → generation

Answerable questions split by whether a labelled page reached the model's context (the E4 question, asked of the context the answer was generated from).

| Context | Answers | Faithfulness | Full relevance |
|---|---|---|---|
| relevant page in context | 4 | 0.791 [0.58–1.00] (n=4) | 1.000 |
| no relevant page in context | 0 | – | – |

## Relevance

Answerable: {'full': 4, 'partial': 0, 'off_topic': 0, 'refusal': 0}. Negatives: {'full': 1, 'partial': 0, 'off_topic': 0, 'refusal': 0}.

Out-of-corpus negatives, refusals per grounding band (a refusal is asked for only under `strict`; `loose` / `none` allow a general-knowledge answer): strict 0/0, loose 0/1, none 0/0.

## Absolute gate (used when no paired comparison is possible)

Strict-band faithfulness 1.000 (≥ 0.9), contradicted-claim rate 0.000 (≤ 0.05), full relevance on answerable 1.000 (≥ 0.8): **pass**.

## Per question

| Id | Type | Band | Faithfulness | Claims (s/n/c) | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|
| g-001 | generated | loose | 0.58 | 7/5/0 | full | 10/10 |
| g-010 | generated | strict | 1.00 | 9/0/0 | full | 6/6 |
| g-025 | generated | loose | 1.00 | 13/0/0 | full | 18/18 |
| h-03 | hard | loose | 0.58 | 11/8/0 | full | 14/14 |
| n-01 | negative | loose | – | 0/0/0 | full | 0/0 |
