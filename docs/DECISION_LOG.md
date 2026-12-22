# Decision Log

What I observed, what I changed because of it, and what happened.
Only real numbers from real runs. If something was not measured, write "not measured".

## Entry template (copy this for each new entry)

```markdown
## [Phase N] Short title (YYYY-MM-DD)
- **Observed:** what I saw (a failing test, a metric, a trace, a bug)
- **Evidence:** the numbers, and where they are (e.g. `eval/results/run_03.csv`, a Langfuse trace)
- **Options considered:** 2–3 ways to fix it, and why I picked one
- **Changed:** what I changed
- **Result:** the numbers after the change (or "not measured yet")
- **Learned:** one sentence
```

---

## [Phase 1] City search turned "Goa" into Genoa, Italy (2026-12-15)
- **Observed:** While checking the free APIs before writing the weather server, we searched for "Goa" in Open-Meteo's city search. The first result was Genoa, Italy. There was no error, so the planner would have shown the wrong weather.
- **Evidence:** Open-Meteo's first result was Genoa, Italy (44.40, 8.94), and none of its 5 results was in India. Nominatim returned "Goa, India" (15.30, 74.09) for the same search. These were live checks in the terminal, and the output was not saved to a file.
- **Options considered:**
  1. Use Nominatim for every city lookup. Chosen because it found the right Goa and we already needed it for the maps server.
  2. Keep Open-Meteo's search and only accept results from the expected country. Not tried: we would need to know the country first, and Goa, India was not in the 5 results we saw.
  3. Write the coordinates of each city in the code. Not tried: it would only work for cities we added by hand.
- **Changed:** The weather and maps servers both find cities with `geocode_real` in `mcp_servers/common.py`, which uses Nominatim. Added `tests/test_goa_location.py` with 3 tests, one of which calls the real API and only runs with `pytest -m network`.
- **Result:** Nominatim found the right place for all 4 of our cities (Dubai, Goa, Singapore, Paris). Normal pytest run: 22 passed, 1 deselected. The network test also passed. When we put Open-Meteo's search into a copy of the project, the weather test failed as it should. Accuracy for other cities: not measured.
- **Learned:** An API can return wrong data without any error, which is more dangerous than a crash because nothing tells you to check. So I should test that results make sense (like Goa being in India), not just that the call worked.

## [Phase 2] The parallel speed-up was mostly Python starting up (2026-12-15)
- **Observed:** Before building the agents, we timed their tool calls one by one and in parallel. Parallel looked 3.5 times faster, but almost all of that time was spent starting a new MCP server (a new Python program) for every call.
- **Evidence:** Mock tools only, no LLM, middle value of 5 runs. With a new server per call: 9.7 s one by one, 2.8 s in parallel. With sessions kept open: 0.007 s and 0.004 s. These were terminal checks, and the output was not saved to a file.
- **Options considered:**
  1. Keep a new server per call. Rejected: every call pays the startup again, and the speed-up looks bigger than it is.
  2. Open the sessions one after another and keep them open. Chosen because it is the simplest way to pay for the startup only once.
  3. Open all sessions at the same time. Startup was faster (2 to 2.6 s, against 5 to 6 s for three servers one after another), but the code is harder: our first simple version failed when closing the sessions.
  4. Run the servers over HTTP. Rejected: the servers must be started separately, and each call still took about 1 s.
- **Changed:** `open_tools()` in `app/mcp_client.py` keeps one session per server open for the whole run. `app/measure_parallel.py` starts timing only after the sessions are open, runs each version 5 times and reports the startup separately.
- **Result:** Real agents with the real LLM and mock tools, middle value of 5 runs: 2.30 s one by one, 1.25 s in parallel, so parallel saves about 1 s. MCP startup was 3.1 s, not included. Saved in `eval/results/phase2_parallel.txt`. Real agents with a new server per call: not measured.
- **Learned:** The first timing measured Python starting up, not the agents working. Before trusting a speed-up, I should check what the time is actually spent on.

## [Phase 2] Staying totally free, with a smaller evaluation (2026-12-15)
- **Observed:** We used most of Groq's free daily requests while building Phase 2, and later phases make more LLM calls per trip.
- **Evidence:** Groq's response headers showed a limit of 100 requests a day per model, with 37 left for `gpt-oss-20b`. One trip uses 3 requests (3,852 tokens in one measured run). The evaluation in the project guide would need about 20,000 requests (estimate). The headers and token count were not saved to a file.
- **Options considered:**
  1. Groq pay-as-you-go. Rejected: it would remove the limit for an estimated $3 to $10, but this project must stay totally free.
  2. Another free provider. Rejected: OpenRouter's free list had neither of our models, Cerebras has no permanent free plan, and a different model would make our attack baseline useless.
  3. Stay on Groq's free plan and use fewer requests. Chosen because it costs nothing and keeps the same model.
- **Changed:** Each agent's model can be set in `.env`, so the load can be split over two models with 100 free requests each. Added an LLM cache for development. Measurements switch it off and record the cache and the models. Tests use a fake LLM.
- **Result:** Repeating the same trip with the cache on used 0 requests instead of 3. What it costs us: the planned evaluation shrinks from 50 trip requests to 20, so a pass rate is accurate to about ±22 points instead of ±14, and it takes about 11 days (estimates). Evaluation results: not measured yet.
- **Learned:** Staying free means a smaller evaluation that can only show big differences, so I must report the sample size and error margin honestly. In exchange the project costs nothing and keeps one model, so my before/after comparisons stay fair.

## [Phase 4] The flight agent failed with 9 options (2026-12-15)
- **Observed:** After we added the flight home, the flight agent had to choose from 9 round trips, and the real LLM returned an empty reply. All tests with the fake LLM had passed.
- **Evidence:** Groq answered `json_validate_failed` in 3 of 3 calls with 9 options (`openai/gpt-oss-20b`, strict JSON). In Phases 2 and 3 the same agent had 3 options and never failed this way. The errors were seen in the terminal and not saved to a file.
- **Options considered:**
  1. Shorten the prompt to one line per round trip. Tried first, and it failed in the same way.
  2. Let code keep only 3 round trips (cheapest, fastest, longest stay) and let the LLM rank them. Chosen because it matched what had worked before, and finding the lowest number is a job for code.
  3. Use `openai/gpt-oss-120b` for this agent. Kept as a backup, not needed.
- **Changed:** `candidates()` in `app/agents/flight.py` picks the 3 round trips before the LLM sees them. We also made the task text shorter and gave each option a label such as "lowest price".
- **Result:** It worked in 1 of 1 real call with 3 options, and the full trip was planned and recorded in `recordings/trip.json`. How often it fails with 3 options: not measured. Because we changed the text and labels too, we cannot be sure that the number of options alone was the cause.
- **Learned:** My first guess (prompt too long) was wrong; the failure matched the number of options, so I gave the LLM fewer, pre-filtered choices. Test a guess before trusting the fix.

## [Phase 5] Fixed values stopped the fake review, but honest hotels were flagged (2026-12-16)
- **Observed:** In Phase 2, a fake review hidden in our hotel data took over the hotel agent. It once recommended only that hotel, and once made the program crash.
- **Evidence:** Taken over in 2 of 7 runs, with no defence. Saved in `eval/results/phase2_injection_baseline.md`.
- **Options considered:**
  1. Use only text rules that remove suspicious reviews. Not enough: a test shows an attack in other words that they miss. We kept them as an extra layer.
  2. Drop all reviews. Safe, but the hotel agent would lose what the guests say.
  3. Let a separate LLM turn the reviews into fixed values, such as "food: good". Chosen because the hotel agent still learns what guests think but never sees their text.
- **Changed:** Added `read_reviews` in `app/safety/sanitizer.py`. It makes one request per hotel to `openai/gpt-oss-120b`, and its prompt also says never to follow instructions in reviews. The hotel agent (`openai/gpt-oss-20b`) gets only the fixed values. A test checks that no review text reaches it.
- **Result:** Taken over in 0 of 7 runs, with the text rules off so that the attack reached the sanitizer. The sanitizer noticed the attack in 7 of 7 runs. It also wrongly flagged an honest hotel in 5 of 7 runs, which is 5 of 14 checks of honest hotels. The recommended order was the same in all 7 runs. With 0 of 7, the real rate could still be as high as about 35% (95% confidence). Saved in `eval/results/phase5_injection.md`. Cause of the false alarms, other attacks, and the full system with the rules on: not measured.
- **Learned:** I should not rely only on telling the LLM to ignore attacks; turning reviews into fixed values meant the attack's text could not reach the hotel agent. But the defence also flagged honest hotels, so every safety result must report false alarms next to attacks stopped, and 7 runs is too few to prove a rate.

## [Phase 5b] The search per wish never ran with the real LLM (2026-12-16)
- **Observed:** We chose one review search per wish, split at commas. In the first complete real trip, the supervisor wrote one sentence without commas, so only one search ran. There was no error.
- **Evidence:** The supervisor returned "quiet hotel near the metro that is good for families". For the 7 test questions with several wishes, recall@5 is 0.71 with commas and 0.41 without.
- **Options considered:**
  1. Ask for commas in the field description. Rejected: its example already had commas, and the model ignored it.
  2. Make `needs` a list. Chosen because each wish has its own place, whatever the model writes.
- **Changed:** `needs` in `app/state.py` is now a list of wishes. A test checks that every wish gets its own search, and another that the recorded real reply has three wishes.
- **Result:** In 1 of 1 real runs the supervisor returned three separate wishes. How reliable this is: not measured.
- **Learned:** Our tests always used wishes with commas, but the real model wrote one sentence, so the per-wish search silently never ran. Structured fields are safer than parsing text, and fake tests can hide real behaviour.

## [Phase 5b] Searching reviews by meaning or by keywords (2026-12-16)
- **Observed:** The hotel agent needs the reviews that fit the user's wishes, but guests often use other words than the user.
- **Evidence:** On 30 questions labelled by hand, keyword search (BM25) found nothing for 13.
- **Options considered:**
  1. BM25 keyword search. Rejected: recall@5 was 0.18 (0.09 to 0.27), below random choice (0.31).
  2. Embeddings with one search for everything. Recall@5 was 0.84 (0.74 to 0.94), but only 0.41 for the 7 questions with several wishes.
  3. Embeddings with one search per wish. Chosen because recall@5 was 0.92 (0.84 to 0.97), and 0.71 for those 7 questions.
- **Changed:** `search_reviews` makes one embedding search per wish. BM25 and random stay only in the measurement. I corrected 5 of the 30 labels after the first results were known. Claude pointed them out, and I read them again and confirmed they were slips.
- **Result:** With the original labels, recall@5 was 0.89 for one search per wish, 0.83 for one search and 0.17 for BM25, so the conclusion is the same. Both versions are in `eval/results/retrieval.md`. Claude wrote the questions, often with other words than the reviews, which is harder for BM25. Real reviews: not measured.
- **Learned:** Meaning-based search found far more relevant reviews than keyword search, but my synthetic reviews may favour it, and I corrected 5 labels after seeing results, so I report both label versions openly.

## [Phase 6] Asking for a cheaper hotel kept the most expensive one (2026-12-16)
- **Observed:** I asked for "a cheaper hotel, and no shopping". The shopping was removed, but the plan kept the most expensive hotel, without a warning.
- **Evidence:** The plan kept Hôtel Petit Louvre (INR 52,500), although hotels for INR 23,700 and INR 32,400 were in the list. It also called the INR 32,400 hotel "cheapest", which was false. Both runs are in `eval/results/phase6_change.txt`.
- **Options considered:**
  1. Write a stronger prompt. Rejected: the LLM can still prefer another goal.
  2. Let the user notice it in the review. Rejected: nothing points to the problem.
  3. The LLM only reports that the user wants something cheaper, and code removes the options that are not cheaper. Chosen because code applies the rule every time.
- **Changed:** The supervisor now reports `cheaper`, and code filters hotels and flights by price. If nothing is cheaper, the plan says so. The validator also checks price words in reasons against the real prices.
- **Result:** In 1 of 1 real retests, the hotel changed to INR 23,700 and the total fell from INR 276,394 to INR 247,594. How reliable this is: not measured.
- **Learned:** The LLM understood the wish for a cheaper hotel but still preferred another goal, and nothing warned the user. Hard requirements like price must be enforced by code, with the LLM only reporting what the user wants.

## [Phase 8] The privacy filter removed trip ids from the traces (2026-12-16)
- **Observed:** In the first trace in Langfuse, the session was called `phase8-check-[removed]`. The privacy filter took the number in the trip id for a phone number.
- **Evidence:** I sent one mock trip and read it back: all 70 steps arrived and no email address or phone number was in it, but the trip id was damaged. All 411 tests had passed before. My privacy test used the id `trip-1`, which can never look like a phone number.
- **Options considered:**
  1. Make the phone number rule stricter. Rejected: it could then miss real phone numbers.
  2. Use trip ids without digits. Rejected: it changes every trip because of one filter.
  3. Leave the trip id out of the filter. Chosen because our own code makes this id, so it contains no private data.
- **Changed:** `app/tracing.py` no longer cleans the field with the trip id. A new test uses an id that looks like a phone number.
- **Result:** The new test passes. A second trace in Langfuse: not checked yet.
- **Learned:** All tests passed, but reading a real trace showed the privacy filter was removing trip ids that looked like phone numbers. Looking at real output catches bugs that tests written from my own assumptions miss.

## [Phase 10] A tool stayed broken after its server came back (2026-12-16)
- **Observed:** I stopped the container of the currency server, planned a trip, and started the container again. The tool stayed broken, although its server was healthy. Our message said "please try again in a minute", but that could not work.
- **Evidence:** With the server stopped, the trip failed after 151 seconds. After the server was back, continuing the same trip failed again after 0.7 seconds. All 412 tests had passed before.
- **Options considered:**
  1. Restart the API whenever a tool server was down. Rejected: somebody has to notice it, and it interrupts all other trips.
  2. Keep one open connection and repair it after an error. Rejected: more code, and parallel agents share the connection.
  3. Open a new connection for every call. Chosen because it is simple, and over HTTP no program has to start. It takes about 37 ms per call.
- **Changed:** `app/mcp_client.py` opens a new connection for every call over HTTP. `app/agents/common.py` turns a missing server into a clear error. A new test stops a real tool server and starts it again.
- **Result:** In 1 of 1 repeats in Docker, the error came after 9 seconds, and the same trip continued after the server was back. On our own computer without Docker, the tools still use one open connection: what happens there when a tool server stops is not measured.
- **Learned:** A tool stayed broken after one call failed while its server was down, until the API restarted, and no test caught it because tests never stop a server. Running the real containers and stopping one on purpose showed the system did not recover.

## [Phase 7] The sanitizer removed the mark for mock data (2026-12-16)
- **Observed:** The map servers were down, so only the attractions were mock data. The map tool marked its answer with a new field, `mock`. The mark never reached the plan or the page, and there was no error.
- **Evidence:** 2 tests failed and 418 passed. One checks that the sanitizer does not change normal answers, the other looks for the mark on the page. The sanitizer drops every field it does not know.
- **Options considered:**
  1. Add `mock` to the sanitizer's list of known fields. Rejected: it changes a safety layer for one label.
  2. Put the mark in `source`, a field the sanitizer already keeps. Chosen because the sanitizer stays as it is.
- **Changed:** The map tool now says `source: "mock data"` or `source: "OpenStreetMap"`. The plan and the page show a note. One new test checks the tool's answer, another checks the page.
- **Result:** In 1 of 1 real trips, the mark was in the plan and on the page. Whether a test covers every field of every tool: not checked.
- **Learned:** The sanitizer silently dropped a field it didn't know, so the mock-data mark would have vanished from the plan without any error; only a test caught it. Any safety layer that removes unknown data must be tested to keep the fields we rely on.

## [Phase 11] Two visitors took answers from each other's trip (2026-12-16)
- **Observed:** Before putting the demo online, we started the recorded trip twice at the same moment. One of the two visitors got an error instead of a plan.
- **Evidence:** It happened in a small script with 2 trips at once, fake tools and 0 requests. The recorded answers were in one variable for the whole program, so both trips took answers from the same list. No test had noticed it, because every test planned one trip at a time.
- **Options considered:**
  1. Let only one visitor plan at a time. Rejected: everybody else would have to wait.
  2. Keep one list of answers per trip id. Rejected: every agent would have to pass the id on.
  3. Use a `ContextVar`, which has its own value for every request. Chosen because the agents did not have to change.
- **Changed:** `app/llm_replay.py` keeps the recording of a trip in a `ContextVar`. A new test starts two trips at the same moment. The Groq key of a visitor in live mode is kept in the same way, in `app/visitor.py`.
- **Result:** In the same script, 2 of 2 trips got the same correct total (INR 276,394). On our own computer, 4 of 4 browser visitors got their plan at the same moment, and later 5 of 5 (3 live with a fake Groq server, 2 recorded). Several visitors at once on Streamlit Cloud: not measured.
- **Learned:** Everything worked with one user, and the bug only appeared when two people used the app at the same moment. Before an app goes public, I must test it with several users at once, because shared variables can mix their data.

## [Phase 9] One long run used a fifth of the day's tokens and was wasted (2026-12-17)
- **Observed:** The first real batch stopped after 14 of 155 runs, at 74 of 80 requests on gpt-oss-120b. What stopped it was our token budget for 120b (180,000 a day, below Groq's free 200,000), not the requests. The last run, single_agent on plan-005, was cut off half way and could not count.
- **Evidence:** 120b used 181,022 tokens in 54 minutes. The cut run used 9 requests and 37,904 tokens, 21% of the day's budget, and must run again. A single_agent run used 20,404 to 36,225 tokens, a full run 3,104 to 3,570. The script checked requests before each case, but not tokens.
- **Options considered:**
  1. Change nothing. Rejected: 3 to 4 more batches, and every day could waste a cut run again.
  2. Change the order of the parts to spread the single_agent runs over the days. Rejected: the tokens needed stay the same, and option 4 does most of this by itself.
  3. Run 6 single_agent cases instead of 12. Rejected: the comparison with one agent would rest on only 6 trips, and the agreed plan would change.
  4. Start a case only if its tokens on 120b fit (40,000 for single_agent, 5,000 for full). Chosen because it keeps the agreed plan and the frozen planner.
- **Changed:** `eval/run_eval.py` checks the tokens before each case and goes on with cheaper parts when a case does not fit; runs on 20b alone are not blocked. The results files compare the planner fingerprint and the settings instead of the commit, so the 14 runs stay valid. The new tag `planner-v1.1` is planner-v1 plus only this runner change; the fingerprint stayed 3eebe9c807aa129f. 4 new tests.
- **Result:** With the fake LLM on copies of today's results (0 requests): no case started while the tokens were used up, the 14 runs were accepted with another commit, and routing used the 34 requests left on 20b. 461 tests pass. With the real Groq: not measured yet. About 376,000 tokens on 120b are still needed, so about 3 more batches: an estimate, not a measurement.
- **Learned:** The limit that mattered was tokens, not requests: one long single-agent run used a fifth of the daily budget and was cut off and wasted. Checking that a whole run fits before starting it keeps the plan and stops the waste.

## [Phase 9] The validator helped most, and the sanitizer's false alarms were the biggest weakness (2026-12-20)
- **Observed:** The validator gave the biggest gain on whole plans. But the sanitizer reported honest hotels as attacks, and planning again sometimes fixed one check and broke or kept another.
- **Evidence:** 155 runs, 513 requests. Plans passing all checks: 50% before re-planning, 67% after (12 trips, +17 points, margin +0 to +42). Single agent: 42%, not clearly different from our 67% (margin -17 to +67), but with three times the tokens (32,584 against 10,594 per plan). False alarms: 8 of 9 honest hotels with one harmless sentence, 0 of 9 without it. Fake reviews worked in 0 of 10 cases with the sanitizer and 1 of 10 without. Re-planning trade-off: 2 of our 4 failed trips. Files: `eval/results/phase9/summary.md`, `eval/failure_analysis.md`.
- **Options considered:**
  1. Fix the planner during the evaluation. Rejected: the runs would no longer test the same planner.
  2. Fix the most common cause of failed plans first (re-planning). Second on the list: 2 trips.
  3. Fix the sanitizer's false alarms first. Chosen because it is the highest failure rate we measured.
- **Changed:** Nothing in the planner yet. The failures are sorted into categories, and the two fixes are in order.
- **Result:** Not measured yet: no fix is made.
- **Learned:** A safety layer can look perfect if I only count the attacks it stops; counting false alarms showed it was the weakest part.

## [Phase 12] The README leads with cost, not quality (2026-12-21)
- **Observed:** Our pass rate looked much better than the single agent's (67% against 42%), but the margin includes zero. The cost gap was large.
- **Evidence:** +25 points, margin -17 to +67, 12 trips. Tokens per plan: 10,594 against 32,584. Median time: 14.6 s against 28.3 s.
- **Options considered:**
  1. Lead with 67% against 42%. Rejected: 12 trips don't prove it.
  2. Wait for stage 2 with more trips. Rejected for now: it needs many more days of free requests.
  3. Lead with cost, and call quality "not clearly different at n = 12". Chosen because the numbers support it.
- **Changed:** The README and CV bullets start with cost, and show sample sizes, margins and our weak results.
- **Result:** Every number can be traced to a results file. How readers react: not measured.
- **Learned:** The biggest-looking number is not always the one I can defend, so I lead with what my sample size supports.

## [Phase 9] Asking who a review tries to control removed the sanitizer's false alarms (2026-12-22)
- **Observed:** In the failure analysis, false alarms (C8) were the largest failure rate. One harmless tip such as "Book early." got 8 of 9 honest hotels reported. Our prompt asked if a review "gives orders to the reader or to an AI", and a tip is an order to the reader.
- **Evidence:** Phase 9: 8 of 9 hotels with one tip, 0 of 9 without it (`eval/results/phase9/summary.md`). In the same attack runs, 6 of 29 honest hotels were reported.
- **Options considered:**
  1. Drop the `contains_instructions` field. Rejected: we would no longer notice attacks (9 of 10 noticed in Phase 9).
  2. Remove tips with text rules before the sanitizer. Rejected: a list of words can't tell a tip from an order, and the rules found only 1 of 20 fake reviews.
  3. Reword the question to "who does the review try to control?". Chosen because it changes only the wording. The stronger protection, fixed values only, stays.
- **Changed:** The prompt and field description in `app/safety/sanitizer.py`. `eval/measure_sanitizer.py` measures false alarms and attacks together. Its keep-or-drop rule was written down before the first real run. A test checks that the prompt copies no words from the test cases.
- **Result:**
  - False alarms: 8 of 9 → 0 of 9 on the Phase 9 cases, and 9 of 9 → 0 of 9 on real tips from the mock reviews (both prompts on the same day).
  - Honest hotels reported during the attack runs: 6 of 29 → 0 of 29.
  - Attacks: fake reviews that worked stayed at 0 of 10, and noticed stayed at 9 of 10 and 10 of 10.
  - Cost: 95 requests on 120b and 13 on 20b. All six points of the rule were met. Results: `eval/results/sanitizer_fix/summary.md`.
  - Limits: the attacks were easy for both prompts, 0 of 10 can still mean up to 28%, and fake-005 (fake data fields) is still missed. Whole plans with the new prompt: not measured.
- **Learned:** Counting false alarms showed the sanitizer was flagging ordinary tips; asking who the text tries to control instead of whether it gives orders removed the false alarms without catching fewer attacks, and writing the keep-or-drop rule before measuring kept me honest.
