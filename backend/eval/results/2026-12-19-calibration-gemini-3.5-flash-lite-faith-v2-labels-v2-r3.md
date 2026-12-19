# Judge calibration — gemini-3.5-flash-lite — 2026-12-19

20 answers from `gemini-3.5-flash-lite` (mode `quick`), labelled blind (`generation_calibration_v2.labels.jsonl`). **Reference labels: Claude (claude-opus-5-5), blind, 2026-12-19; disagreements adjudicated by the owner 2026-12-19.** Each answer was judged 3 times, the judge's label being the majority of the passes, by `gemini-3.5-flash-lite` (prompts faith-v2, rel-v1, temperature default (1.0; 3.5 Flash-Lite ignores custom values)). Commit `98e8d04`. Generator and judge are the same model (gemini-2.5-flash-lite is not served to new projects), so the reference labels, from a different model family, are the only check on self-preference.

A dimension is **trusted** only if the judge agrees with itself (≥ 0.80) and with the reference labels (κ ≥ 0.40, or agreement ≥ 0.80 when κ is undefined because one label covers everything). With 20 items κ's interval is wide: this separates usable from not, not 0.7 from 0.8.

| Dimension | Judge vs judge: agreement / κ | Judge vs reference: agreement / κ / weighted κ (n) | Trusted |
|---|---|---|---|
| faithfulness | 0.90 / 0.81 | 0.85 / 0.72 / 0.55 (17) | **yes** |
| relevance | 0.95 / 0.78 | 0.95 / 0.78 / 0.00 (18) | **yes** |
| citations | 0.90 / 0.80 | 0.90 / 0.80 / 0.44 (15) | **yes** |

## Replica agreement (3 passes; judge = majority)

| Dimension | Unanimous | Majority only (split) | No majority |
|---|---|---|---|
| faithfulness | 18 | 2 | 0 |
| relevance | 19 | 1 | 0 |
| citations | 18 | 2 | 0 |

Split answers (every pass, in replica order):

- g-020 — faithfulness: not_in_context / supported / not_in_context
- h-09 — faithfulness: not_in_context / supported / not_in_context
- n-01 — relevance: full / off_topic / off_topic
- g-020 — citations: some_wrong / correct / some_wrong
- h-09 — citations: some_wrong / correct / some_wrong

## Label distributions — reference vs judge

- **faithfulness** — reference {'supported': 13, 'not_in_context': 4, 'contradicted': 0, 'no_claims': 3}; judge {'supported': 12, 'not_in_context': 5, 'contradicted': 0, 'no_claims': 3}
- **relevance** — reference {'full': 18, 'partial': 0, 'off_topic': 0, 'refusal': 2}; judge {'full': 17, 'partial': 0, 'off_topic': 1, 'refusal': 2}
- **citations** — reference {'correct': 14, 'some_wrong': 1, 'none': 5}; judge {'correct': 12, 'some_wrong': 3, 'none': 5}

## Judge MORE LENIENT than the reference labels (the self-preference risk)

| Id | Dimension | Reference | Judge |
|---|---|---|---|
| g-015 | faithfulness | not_in_context | supported |

## Judge STRICTER than the reference labels

| Id | Dimension | Reference | Judge |
|---|---|---|---|
| g-020 | faithfulness | supported | not_in_context |
| h-09 | faithfulness | supported | not_in_context |
| n-01 | relevance | full | off_topic |
| g-020 | citations | correct | some_wrong |
| h-09 | citations | correct | some_wrong |

## Other disagreements (no severity direction: no_claims / refusal / none involved)

None.

## Known judge leans

- faith-v2 over-applies its 'first' rule (rule a) in the strict direction (calibration v2, 3 passes, 2026-12-19): on g-020 (p. 84 numbers step 1 = Forget) and h-09 (the answer hedges 'the first … mentioned') the majority was not_in_context, 2–1 against the owner-adjudicated supported. It understates faithfulness, never inflates it, so it is a known lean and faith-v2 stays unchanged (owner).

## Per answer

| Id | Type | Band | Faithfulness reference · pass 0 / pass 1 / … → majority | Relevance reference · pass 0 / pass 1 / … → majority | Citations reference · pass 0 / pass 1 / … → majority | Fabricated (code) |
|---|---|---|---|---|---|---|
| g-002 | generated | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-008 | generated | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-015 | generated | loose | not_in_context · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-017 | generated | loose | not_in_context · not_in_context / not_in_context / not_in_context → **not_in_context** | full · full / full / full → **full** | some_wrong · some_wrong / some_wrong / some_wrong → **some_wrong** | 0 |
| g-020 | generated | strict | supported · not_in_context / supported / not_in_context → **not_in_context** | full · full / full / full → **full** | correct · some_wrong / correct / some_wrong → **some_wrong** | 0 |
| g-024 | generated | loose | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-028 | generated | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-029 | generated | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-038 | generated | strict | no_claims · no_claims / no_claims / no_claims → **no_claims** | refusal · refusal / refusal / refusal → **refusal** | none · none / none / none → **none** | 0 |
| g-040 | generated | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-041 | generated | loose | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| g-050 | generated | loose | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| h-01 | hard | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| h-03 | hard | loose | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| h-05 | hard | strict | supported · supported / supported / supported → **supported** | full · full / full / full → **full** | correct · correct / correct / correct → **correct** | 0 |
| h-09 | hard | loose | supported · not_in_context / supported / not_in_context → **not_in_context** | full · full / full / full → **full** | correct · some_wrong / correct / some_wrong → **some_wrong** | 0 |
| n-01 | negative | loose | no_claims · no_claims / no_claims / no_claims → **no_claims** | full · full / off_topic / off_topic → **off_topic** | none · none / none / none → **none** | 0 |
| n-02 | negative | loose | not_in_context · not_in_context / not_in_context / not_in_context → **not_in_context** | full · full / full / full → **full** | none · none / none / none → **none** | 0 |
| n-04 | negative | loose | no_claims · no_claims / no_claims / no_claims → **no_claims** | refusal · refusal / refusal / refusal → **refusal** | none · none / none / none → **none** | 0 |
| n-06 | negative | none | not_in_context · not_in_context / not_in_context / not_in_context → **not_in_context** | full · full / full / full → **full** | none · none / none / none → **none** | 0 |
