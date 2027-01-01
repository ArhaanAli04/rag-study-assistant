# Wait before the first frame, web search off — 2026-12-31

Seconds, on the development machine. Before: tag, then parts one by one. After: parts in parallel, tag beside them.

| Question | Ran first | Before: tag | Before: retrieval | **Before: wait** | After: tag (not waited for) | **After: wait** |
|---|---|---|---|---|---|---|
| h-05 | before | 0.71 | 1.03 | 1.73 | 4.21 | 0.54 |
| g-013 | after | 0.69 | 0.97 | 1.66 | 3.20 | 0.49 |
| g-021 | before | 3.32 | 0.98 | 4.30 | 3.73 | 0.55 |
| g-052 | after | 4.09 | 0.96 | 5.04 | 3.90 | 0.50 |
| mean | | 2.20 | 0.98 | 3.18 | 3.76 | 0.52 |
| median | | 2.01 | 0.97 | 3.02 | 3.81 | 0.52 |
