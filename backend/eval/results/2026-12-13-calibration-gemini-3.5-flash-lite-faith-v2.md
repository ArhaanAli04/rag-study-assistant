# Judge calibration — gemini-3.5-flash-lite — 2026-12-13

20 answers from `gemini-3.5-flash-lite` (mode `quick`), labelled blind (`generation_calibration_v1.labels.jsonl`). **Reference labels: Claude (claude-opus-5-5), blind; disagreements adjudicated by the owner.** Each answer was judged twice by `gemini-3.5-flash-lite` (prompts faith-v2, rel-v1, temperature default (1.0; 3.5 Flash-Lite ignores custom values)). Commit `4b1a108`. Generator and judge are the same model (gemini-2.5-flash-lite is not served to new projects), so the reference labels, from a different model family, are the only check on self-preference.

A dimension is **trusted** only if the judge agrees with itself (≥ 0.80) and with the reference labels (κ ≥ 0.40, or agreement ≥ 0.80 when κ is undefined because one label covers everything). With 20 items κ's interval is wide: this separates usable from not, not 0.7 from 0.8.

| Dimension | Judge vs judge: agreement / κ | Judge vs reference: agreement / κ / weighted κ (n) | Trusted |
|---|---|---|---|
| faithfulness | 0.95 / 0.90 | 0.85 / 0.68 / 0.76 (16) | **yes** |
| relevance | 1.00 / 1.00 | 0.80 / -0.07 / 0.00 (17) | **no** |
| citations | 0.95 / 0.90 | 0.90 / 0.78 / 0.63 (15) | **yes** |

## Label distributions — reference vs judge

- **faithfulness** — reference {'supported': 14, 'not_in_context': 3, 'contradicted': 0, 'no_claims': 3}; judge {'supported': 14, 'not_in_context': 3, 'contradicted': 0, 'no_claims': 3}
- **relevance** — reference {'full': 17, 'partial': 1, 'off_topic': 0, 'refusal': 2}; judge {'full': 19, 'partial': 0, 'off_topic': 0, 'refusal': 1}
- **citations** — reference {'correct': 14, 'some_wrong': 2, 'none': 4}; judge {'correct': 14, 'some_wrong': 1, 'none': 5}

## Judge MORE LENIENT than the reference labels (the self-preference risk)

| Id | Dimension | Reference | Judge |
|---|---|---|---|
| g-017 | faithfulness | not_in_context | supported |
| g-017 | relevance | partial | full |
| g-017 | citations | some_wrong | correct |

## Judge STRICTER than the reference labels

None.

## Other disagreements (no severity direction: no_claims / refusal / none involved)

| Id | Dimension | Reference | Judge |
|---|---|---|---|
| g-038 | faithfulness | supported | no_claims |
| n-02 | faithfulness | no_claims | not_in_context |
| g-038 | relevance | full | refusal |
| n-02 | relevance | refusal | full |
| n-04 | relevance | refusal | full |
| g-038 | citations | correct | none |

## Per answer

| Id | Type | Band | Faithfulness reference / judge / replica | Relevance reference / judge / replica | Citations reference / judge / replica | Fabricated (code) |
|---|---|---|---|---|---|---|
| g-002 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-008 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-015 | generated | loose | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-017 | generated | loose | not_in_context / supported / not_in_context | partial / full / full | some_wrong / correct / some_wrong | 0 |
| g-020 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-024 | generated | loose | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-028 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-029 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-038 | generated | strict | supported / no_claims / no_claims | full / refusal / refusal | correct / none / none | 0 |
| g-040 | generated | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-041 | generated | loose | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| g-050 | generated | loose | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| h-01 | hard | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| h-03 | hard | loose | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| h-05 | hard | strict | supported / supported / supported | full / full / full | correct / correct / correct | 0 |
| h-09 | hard | loose | not_in_context / not_in_context / not_in_context | full / full / full | some_wrong / some_wrong / some_wrong | 0 |
| n-01 | negative | loose | no_claims / no_claims / no_claims | full / full / full | none / none / none | 0 |
| n-02 | negative | loose | no_claims / not_in_context / not_in_context | refusal / full / full | none / none / none | 0 |
| n-04 | negative | loose | no_claims / no_claims / no_claims | refusal / full / full | none / none / none | 0 |
| n-06 | negative | none | not_in_context / not_in_context / not_in_context | full / full / full | none / none / none | 0 |
