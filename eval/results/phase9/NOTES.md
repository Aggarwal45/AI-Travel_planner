<!-- Notes on the Phase 9 batches that the result files alone do not show.
     Written by hand. eval/report.py does not read this file. -->

# Notes on the Phase 9 results

## 2026-12-20: one request refused by the per-minute limit

- **What happened:** at 16:57 Groq refused one request on `openai/gpt-oss-120b`: "Rate limit reached ... requests per minute (RPM): Limit 10, Used 10". It was the run `without_advice|alarm-001|1`. The runner did not count that run and stopped ("Stopped. Continue later."). 1 request was wasted. The run was repeated in the next batch.
- **What the meter saw:** by its own log (`requests.jsonl`), the meter never had more than 9 requests on 120b in any 60 seconds, as `REQUESTS_PER_MINUTE = 9` in `eval/meter.py` allows.
- **Likely cause, not proven:** Groq counts its minute a little differently from our rolling 60 seconds. The meter sends the next request as soon as the oldest one is 60 seconds old. Around the refusal, our log shows up to 11 requests in 62 seconds, so a difference of 1 or 2 seconds is enough to pass Groq's limit of 10.
- **Corrected on 2026-12-21:** this note first suspected quiet retries of the Groq client (`LLM_MAX_RETRIES = 2` in `app/config.py`). That was wrong: `eval/run_eval.py` sets it to 0 before a batch starts, also in the frozen copy, so the client made no hidden retries.
- **What we changed:** nothing. The frozen planner (`planner-v1.1`) and `eval/meter.py` stay as they are, so all runs keep the same setup.
- **Effect on the results:** none on the saved runs. A refused request is a rate limit, not an answer of the LLM, so it never counts as a result.
