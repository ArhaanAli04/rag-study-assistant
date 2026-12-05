# Post 10 — Projects, connectors and memory: Claude-style features in a study assistant

Publish after: Day 55 (memory shipped) · Fed by days: 18–20, 40–43, 53–55 · Format: text + short demo video + 2–3 images

## Hook
"Chat with your notes" breaks down once you have five courses. So I added what Claude has:
projects that keep each course's files and chats separate, connectors that pull material in
from Google Drive, Notion, the web and YouTube lectures, and a memory that remembers how you
learn, without letting a malicious document write itself into it.

## Concepts to explain (plain words)
- Scoped retrieval: a project is just one more filter in the WHERE clause, next to the user, but
  every cache key and every feature has to respect it, or results leak between courses
- OAuth with incremental, least-privilege scopes (Google `drive.file` + Picker): the app can see
  only the files you pick; refresh tokens stored encrypted
- Connectors as one interface (connect, list, import, sync, disconnect); imported content is as
  untrusted as an upload
- SSRF: why "import a web page by URL" has to refuse internal addresses
- Long-term memory vs. conversation memory: extracting durable facts, deduplicating them,
  retrieving the relevant ones per chat
- Memory poisoning: memories come only from the user's own words, never from documents or the web
- User control: view, edit, delete, incognito

## Outline (post + video)
1. Hook
2. Demo: create a project per course → upload → a chat cites only that course
3. Demo: import a Google Doc, a Notion page and a YouTube lecture into a project
4. Demo: say a preference once → a new chat uses it → edit it on the Memory page
5. How projects scope retrieval and caches (diagram)
6. How connectors stay least-privilege (scopes, Picker, encrypted tokens)
7. How memory is written, retrieved and protected from injection (diagram)
8. Lesson + repo link

## Visuals needed
- [ ] Screen recording of the three demos (demo documents and a demo Google/Notion account only)
- [ ] Diagram: user → project → documents/chats/memories, and where project_id filters
- [ ] Diagram: memory write path (user turns only) vs. blocked paths (documents, web, imports)
- [ ] Screenshot: Settings → Connections and the Memory page

## Material log
<!-- /run-day appends one entry per day below, newest last. -->

### Day 18 — 2026-11-19 / 2026-11-20 — Projects data model, API and project-scoped retrieval
- Takeaway: a project is one more filter next to "this user" in every search, but it only keeps
  courses apart if every cache key and every prompt respects it too.
- Numbers:
  - Live check, local stack, two demo PDFs (photosynthesis, French Revolution): 8 of 8 steps
    passed. A Biology chat cited only `photosynthesis.pdf`, a History chat only
    `french_revolution.pdf`. After the move, the Biology chat cited both. A No-project chat cited
    neither. The instructions were followed (3 bullets).
  - The retrieval eval was unchanged by the new filter: Hit@5 50/55, MRR@5 0.808, 0 API calls.
  - Tests: backend 396 → 438, frontend 42 → 84.
- Capture now:
  - [x] `docs/posts/assets/post10-projects-panel.png`: the Projects panel (owner, 2026-11-20)
  - [x] `docs/posts/assets/post10-chat-scope.png`: a project chat with its header's project line
        (owner, 2026-11-20)
- Make when writing the post:
  - [ ] Diagram: user → project → documents / chats, with the two places `project_id` filters (the
        `documents` join in both searches) and the two cache keys that carry the scope (L1,
        semantic cache)
  - [ ] Code card: the scope condition (`app/db/scope.py`, `sql_condition`) next to the search's
        WHERE clause
  - [ ] Code card: the fenced instructions block in the final user turn (`project_instructions_block`)
  - [ ] Table card: the 5 chat steps (A, A again, B, after the move, No project) → what each cited
- Lesson / quote: "The project filter was one line of SQL. Making sure no cache replayed project A's
  answer in project B was the actual work."
- Concept source: docs/briefs/day18.md#the-concept

### Day 19 — 2026-11-21 / 2026-12-02 — Projects UI
- Takeaway: projects got their own pages (a card per course, and a page per course with its files,
  instructions and chats), and "New chat in this project" is now one click instead of four.
- Numbers:
  - Tests: frontend 84 → 122, backend 438 → 439 (last activity now counts uploads).
  - Time bug found on the way: naive UTC times read as local time on 4 screens. Document times and
    chat-export times were 5h30 early for an IST user; concept-map and "member since" dates could be
    a day off near midnight. Fixed with one shared helper.
  - Live check: not run on Day 19; deferred to Day 20, before v0.4.0.
- Capture now:
  - [ ] nothing today: the live check (and its screens) moved to Day 20. Capture there: the
        `/projects` cards with "Active just now", and a project page with files, instructions and a
        chat
- Make when writing the post:
  - [ ] Before / after flow: starting a project chat in 4 steps (Day 18 picker) vs 1 click from the
        project page
  - [ ] Code card: `parseServerTime` (`frontend/src/utils/serverTime.js`), with the 10:00 UTC →
        "10:00" vs "15:30" example
  - [ ] Table card: URL → what opens (`/chat?project=7`, `/chat?session=42`, archived or unknown id
        → No project with a note)
- Lesson / quote: "A time with no time zone isn't a time, it's a guess. The browser guessed 'local'
  and showed every upload five and a half hours early."
- Concept source: docs/briefs/day19.md#the-concept

### Day 20 — 2026-12-04 / 2026-12-05 — Project scope everywhere
- Takeaway: a course's concept maps and quizzes now come only from that course's files, so a map or
  quiz for one course can't use another course's notes. The sidebar can show one course's chats, and
  an exported chat says which course it came from.
- Numbers:
  - Tests: backend 439 → 456, frontend 122 → 154.
  - Live check (2026-12-05, demo PDFs, one throwaway account): Day 19's deferred 13 steps all ok;
    Day 20 7 of 8 ok (one optional step skipped).
  - Same question, same account, three chats:
    - Biology: generated;
    - No project: no replay of Biology's answer; it cited only the No-project file (3.9 s);
    - a second Biology chat: a cache hit, Biology's answer in 1.6 s.
  - A Biology map and a Biology quiz cited only Biology's 2 files, never the No-project PDF that matched
    the topic. A topic the course doesn't cover ("French Revolution") was refused rather than invented.
- Capture now:
  - [x] `docs/posts/assets/post10-project-cards.png`: `/projects`, "2 files · 1 chat · Active just now"
        (owner, 2026-12-05)
  - [x] `docs/posts/assets/post10-project-page.png`: a project page with files, instructions, chats and
        concept maps (owner)
  - [x] `docs/posts/assets/post10-project-map.png`: a project map whose node sources are only the
        project's files (owner)
  - [x] `docs/posts/assets/post10-project-quiz.png`: a project quiz with "Based on Biology: …" (owner)
  - [x] `docs/posts/assets/post10-sidebar-filter.png`: the chat sidebar filtered to one project (owner)
- Make when writing the post:
  - [ ] Diagram: one project → files, chats, maps, quizzes, with the one scope value (`DocumentScope`)
        every reader of the index now receives
  - [ ] Table card: the three-chat cache check (chat → scope → hit or miss → cited file → time)
  - [ ] Code card: `generate_project_quiz`, retrieve within the project, then refuse with a 422 when
        nothing is found or the model answers `NOT_COVERED`
- Lesson / quote: "The scope bug I found wasn't in the app; it was in the tests. One shared fake Redis
  plus a test that restarts user ids, and a new user replayed an old user's cached answer: the exact
  production bug we fixed on Day 14."
- Concept source: docs/briefs/day20.md#the-concept
