# Generation eval — gemini-3.5-flash-lite — 2026-12-15

Dataset `retrieval_v1.jsonl` (3 questions, sha256 `048a64094f77`), commit `03a5d81` (app/ or eval/ had uncommitted changes). Generator `gemini-3.5-flash-lite`, mode `quick`, temperature default (LLMClient sets none), prompt `chat-answer` version `repo`. Judge `gemini-3.5-flash-lite` (prompts faith-v2, rel-v1), temperature default (1.0; 3.5 Flash-Lite ignores custom values). Retrieval: baseline config (web off, L1 off), top_k=5. Judged 3 of 3.

**How to read this.** Faithfulness = supported claims / all claims of an answer, judged against exactly the text the model was given; refusals have no claims and no score. `not_in_context` is allowed under `loose` and `none` grounding (the prompt permits general knowledge there) and is a violation under `strict`; `contradicted` is a bug under every band. Means with 95% bootstrap intervals.

## Headline

| Metric | Value |
|---|---|
| Faithfulness, all scored answers | 1.000 [1.00–1.00] (n=2) |
| Faithfulness, strict band | 1.000 [1.00–1.00] (n=1) |
| Claims: supported / not_in_context / contradicted | 7 / 0 / 0 of 7 |
| Contradicted-claim rate | 0.000 |
| Full relevance, answerable | 1.000 (n=2) |
| Abstention: answerable / negatives | 0.000 / 0.000 |
| Citations: valid / fabricated / malformed | 11 / 0 / 0 (valid rate 1.000) |
| Answers with ≥1 citation | 2 of 3 |
| Judge: cited claims the citation supports | 1.000 |

## By grounding band

| Band | Answers | Faithfulness | not_in_context rate | Contradicted rate |
|---|---|---|---|---|
| strict | 1 | 1.000 [1.00–1.00] (n=1) | 0.000 | 0.000 |
| loose | 2 | 1.000 [1.00–1.00] (n=1) | 0.000 | 0.000 |
| none | 0 | – | – | – |

## Retrieval → generation

Answerable questions split by whether a labelled page reached the model's context (the E4 question, asked of the context the answer was generated from).

| Context | Answers | Faithfulness | Full relevance |
|---|---|---|---|
| relevant page in context | 2 | 1.000 [1.00–1.00] (n=2) | 1.000 |
| no relevant page in context | 0 | – | – |

## Relevance

Answerable: {'full': 2, 'partial': 0, 'off_topic': 0, 'refusal': 0}. Negatives: {'full': 1, 'partial': 0, 'off_topic': 0, 'refusal': 0}.

Out-of-corpus negatives, refusals per grounding band (a refusal is asked for only under `strict`; `loose` / `none` allow a general-knowledge answer): strict 0/0, loose 0/1, none 0/0.

## Absolute gate (used when no paired comparison is possible)

Strict-band faithfulness 1.000 (≥ 0.9), contradicted-claim rate 0.000 (≤ 0.05), full relevance on answerable 1.000 (≥ 0.8): **pass**.

## Per question

| Id | Type | Band | Faithfulness | Claims (s/n/c) | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|
| g-001 | generated | loose | 1.00 | 3/0/0 | full | 4/4 |
| h-01 | hard | strict | 1.00 | 4/0/0 | full | 7/7 |
| n-01 | negative | loose | – | 0/0/0 | full | 0/0 |
