# Touchline AI use log

I used Codex for project planning, implementation, testing, and documentation. This log summarizes my sessions in 2026.

| Date | What I asked Codex to do | What I kept or changed, and why |
| --- | --- | --- |
| Oct 8 | Compare two-person capstone ideas. | I prioritized real data and a measurable algorithm decision. |
| Oct 9 | Explore football sequence search and replay. | I chose this idea because a viewer could trace each answer to recorded match events. |
| Oct 10 | Review my partner’s possession counterexample. | We checked the acting team on each event. Opponents can touch the ball within the same official possession group. |
| Oct 12 | Draft the pre-proposal. | I kept full scan and inverted index as alternatives we could compare on identical queries. |
| Oct 15 | Check data access and compare topics. | I kept football after confirming we could inspect StatsBomb’s public event files. |
| Oct 17 | Define the deliverables. | I prioritized event evidence and a static pitch diagram because recorded coordinates support both. |
| Oct 21 | Plan the implementation. | I put retrieval before the interface so we could check answers independently. |
| Oct 23 | Inspect sample records and revise the plan. | I chose a small development dataset so we could repeat imports during testing. |
| Nov 11 | Set up the repository, import data, and validate queries. | I kept pinned source files and a reproducible eight-match SQLite build so both partners could test the same records. |
| Nov 12 | Walk through a spatial query. | I kept separate start and end filters because passes from the left can finish elsewhere. |
| Nov 15 | Implement and benchmark both search engines. | I kept the scan as a baseline and required the index to return identical event evidence. Equal counts alone could hide wrong matches. |
| Nov 15 | Build pitch diagrams and animated replay. | I kept the source timeline beside playback so viewers could distinguish recorded actions from interpolated movement. |
| Nov 16 | Redesign the match screen. | I chose one active match and English labels to make the search scope clear. |
| Nov 17 | Connect manual filters to retrieval. | I kept manual search so we could test conditions directly. |
| Nov 18 | Review the remaining development steps. | I prioritized testing question interpretation before enabling live model calls. |
| Nov 19 | Add natural-language search using simulated responses. | I kept one Search button and optional filter adjustments so a simple question took one submission. |
| Nov 25 | Connect OpenRouter and test real questions. | A left-flank pass query exposed an endpoint error. We tightened the zone and endpoint validation and reran the original question. |
| Nov 30 | Deploy a private app for my partner. | I chose server-side credentials so both of us could test the same deployment. |
| Dec 1 | Review the revised rubric and a teammate’s failed search. | The same search worked in manual mode, which narrowed the problem to model access. |
| Dec 2 | Retest the live parser and improve the results list. | I kept the applied conditions beside the count and added time, players, and shot outcome so users could choose a replay. |
| Dec 3 | Investigate missing Argentina goals in the 2022 final. | We changed single-shot searches to include rebounds in the same group. The result contained 20 shots and all three goals. |
| Dec 3 | Expand match selection and add player filters. | I kept partial-tournament labels for the 249-match catalog and a player picker for ambiguous surnames, so users could resolve “Costa” before searching. |
| Dec 3 | Add examples beyond shots and goals. | I kept editable, match-specific questions. The live Portugal–Spain pass-then-carry example returned the same 62 sequences as the local ten-second query. |
| Dec 3 | Review the submission documents and draft this log. | I kept the verified proposal evidence and noted two suggested spec corrections about filter submission and benchmark timing. |
| Dec 5 | Review our five-slide demo and revise the English narration. | I kept the replay of sequence four because the event table shows a French touch between Molina’s pass and Álvarez’s shot. I added the extra-time split and distinguished the ten sequences in the final from the 56 in the eight-match benchmark. |
| Dec 5 | Check whether a grader could follow the README in a fresh clone and fix the pytest import failure. | I added the repository root to pytest’s import path so the tests could load the catalog scripts. The first clean run skipped the real-data check, so I moved the development database setup before pytest in the README. |
