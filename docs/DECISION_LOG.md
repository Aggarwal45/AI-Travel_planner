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
