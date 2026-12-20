<!-- Notes on the Phase 9 batches that the result files alone do not show.
     Written by hand. eval/report.py does not read this file. -->

# Notes on the Phase 9 results

## 2026-12-20: one request refused by the per-minute limit

- **What happened:** at 16:57 Groq refused one request on `openai/gpt-oss-120b`: "Rate limit reached ... requests per minute (RPM): Limit 10, Used 10". It was the run `without_advice|alarm-001|1`. The runner did not count that run and stopped ("Stopped. Continue later."). 1 request was wasted. The run was repeated in the next batch.
- **What the meter saw:** by its own log (`requests.jsonl`), the meter never had more than 9 requests on 120b in any 60 seconds, as `REQUESTS_PER_MINUTE = 9` in `eval/meter.py` allows.
- **Suspected cause, not proven:** the Groq client may try a request again quietly. The planner sets `LLM_MAX_RETRIES = 2` (`app/config.py`) and passes it to the chat model as `max_retries` (`app/llm.py`). Such a retry happens inside the client, outside the meter, so it would count at Groq but not in our log. Groq may also count its minute a little differently from our rolling 60 seconds. We did not test either explanation.
- **What we changed:** nothing. The frozen planner (`planner-v1.1`) and `eval/meter.py` stay as they are, so all runs keep the same setup.
- **Effect on the results:** none on the saved runs. A refused request is a rate limit, not an answer of the LLM, so it never counts as a result.
