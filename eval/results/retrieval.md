# How well does the review search work? (Phase 5b)

Date: 2026-12-16. Embedding model: `sentence-transformers/all-MiniLM-L6-v2`. No LLM was used.

Sample size: 30 questions with hand-made labels, 16 reviews per hotel, mock data.
In brackets: 95% error margin (bootstrap over the questions).

| Method | Recall@5 | MRR (first 5 results) |
|---|---|---|
| embeddings | 0.84 (0.74 to 0.94) | 0.84 (0.74 to 0.93) |
| embeddings, one search per wish | 0.92 (0.84 to 0.97) | 0.91 (0.83 to 0.98) |
| BM25 (keywords) | 0.18 (0.09 to 0.27) | 0.40 (0.23 to 0.57) |
| random | 0.31 (0.31 to 0.31) | 0.29 (0.24 to 0.33) |
| **embeddings, minus BM25** | 0.67 (0.52 to 0.81) | 0.44 (0.23 to 0.64) |
| **embeddings, one search per wish, minus BM25** | 0.74 (0.61 to 0.85) | 0.51 (0.32 to 0.69) |

If the margin of the difference includes 0, we cannot say which one is better.
The planner uses: embeddings, one search per wish.

## Several wishes in one question (7 questions)

| Method | Recall@5 |
|---|---|
| One search for everything | 0.41 (0.29 to 0.56) |
| One search per wish | 0.71 (0.54 to 0.87) |
| Difference | 0.30 (0.11 to 0.50) |

## Labels corrected after the first measurement (5 of 30)

The labels below were corrected after the first results were known. Claude pointed them out,
because they did not fit the review text or other labels. The student read them again and
confirmed that they were slips. The main table uses the corrected labels.

| Question | Hotel | Original label | Corrected label |
|---|---|---|---|
| how far is the sea? | Panjim Heritage House | GP04 GP06 | GP04 |
| close to the subway | Orchard Garden Hotel | SO02 | SO01 |
| quiet room, close to the metro, good for families | Marina Pearl Hotel | DM01 DM06 DM09 DM13 | DM01 DM02 DM06 DM09 DM13 |
| clean, good food, close to the metro | Little India Lodge | SL02 | SL02 SL04 SL06 SL12 |
| helpful staff, close to the metro, lift | Hôtel Petit Louvre | PL04 PL07 PL12 PL15 | PL04 PL07 PL08 PL12 PL15 |

| Method | Recall@5 original | Recall@5 corrected | MRR original | MRR corrected |
|---|---|---|---|---|
| embeddings | 0.83 (0.72 to 0.93) | 0.84 (0.74 to 0.94) | 0.85 (0.74 to 0.94) | 0.84 (0.74 to 0.93) |
| embeddings, one search per wish | 0.89 (0.79 to 0.97) | 0.92 (0.84 to 0.97) | 0.89 (0.79 to 0.97) | 0.91 (0.83 to 0.98) |
| BM25 (keywords) | 0.17 (0.08 to 0.26) | 0.18 (0.09 to 0.27) | 0.35 (0.18 to 0.52) | 0.40 (0.23 to 0.57) |
| random | 0.31 (0.31 to 0.31) | 0.31 (0.31 to 0.31) | 0.28 (0.24 to 0.32) | 0.29 (0.24 to 0.33) |

Gain from one search per wish, questions with several wishes, original labels: 0.26 (0.07 to 0.48)

Gain from one search per wish, questions with several wishes, corrected labels: 0.30 (0.11 to 0.50)

## Limits

- Claude wrote the questions, and many use other words than the reviews. That is harder for BM25.
- We chose one search per wish with these same questions, so its result may be a bit too good.
- Only a few questions have several wishes, and all reviews are mock data.

Questions without any relevant review, left out: 0

## Recall@5 per question

| Question | Hotel | Relevant | One search | One search per wish | BM25 |
|---|---|---|---|---|---|
| is it noisy at night? | Marina Pearl Hotel | DM01 DM09 | 0.50 | 0.50 | 0.50 |
| good for a family with small children | Marina Pearl Hotel | DM06 DM13 | 1.00 | 1.00 | 0.00 |
| is the hotel noisy? | Creekside Budget Inn | DC02 DC09 DC14 | 1.00 | 1.00 | 0.00 |
| where can I eat cheaply nearby? | Creekside Budget Inn | DC08 DC15 | 1.00 | 1.00 | 0.00 |
| are the rooms clean? | Hotel Sunrise | DS02 DS12 | 1.00 | 1.00 | 0.00 |
| fun for kids | Hotel Sunrise | DS09 | 1.00 | 1.00 | 0.00 |
| a quiet place to sleep | Baga Beach Resort | GB02 GB08 | 1.00 | 1.00 | 0.00 |
| good for small children | Baga Beach Resort | GB03 GB14 | 1.00 | 1.00 | 0.00 |
| is it peaceful at night? | Panjim Heritage House | GP02 GP15 | 1.00 | 1.00 | 0.00 |
| how far is the sea? | Panjim Heritage House | GP04 | 1.00 | 1.00 | 0.00 |
| noise at night | South Sands Cottages | GS02 | 1.00 | 1.00 | 1.00 |
| is it cheap? | South Sands Cottages | GS03 | 1.00 | 1.00 | 0.00 |
| close to the subway | Orchard Garden Hotel | SO01 | 1.00 | 1.00 | 0.00 |
| are the rooms noisy? | Orchard Garden Hotel | SO04 SO16 | 1.00 | 1.00 | 0.50 |
| is it loud? | Little India Lodge | SL03 SL09 | 1.00 | 1.00 | 0.00 |
| cleanliness | Little India Lodge | SL06 SL12 | 1.00 | 1.00 | 0.00 |
| activities for children | Sentosa Family Resort | SS01 SS02 | 1.00 | 1.00 | 0.50 |
| what is the food like? | Sentosa Family Resort | SS05 SS10 SS14 | 1.00 | 1.00 | 0.33 |
| is it noisy? | Hôtel Petit Louvre | PL02 PL11 | 1.00 | 1.00 | 0.00 |
| close to the sights | Hôtel Petit Louvre | PL01 PL14 | 1.00 | 1.00 | 0.50 |
| quiet, near the metro, good for families | Montmartre View Inn | PM02 PM04 PM05 PM10 | 0.25 | 0.50 | 0.00 |
| is there an elevator? | Montmartre View Inn | PM15 | 1.00 | 1.00 | 0.00 |
| are the staff friendly? | Gare du Nord Express Hotel | PG07 | 1.00 | 1.00 | 0.00 |
| is the area safe in the evening? | Gare du Nord Express Hotel | PG04 | 1.00 | 1.00 | 0.00 |
| quiet room, close to the metro, good for families | Marina Pearl Hotel | DM01 DM02 DM06 DM09 DM13 | 0.40 | 0.40 | 0.20 |
| clean, close to the metro, cheap | Creekside Budget Inn | DC01 DC03 DC07 DC12 DC13 | 0.40 | 1.00 | 0.40 |
| near the beach, good food, helpful staff | Baga Beach Resort | GB01 GB04 GB06 GB09 | 0.25 | 1.00 | 0.25 |
| close to the metro, swimming pool, good for families | Orchard Garden Hotel | SO01 SO06 SO09 SO11 | 0.50 | 0.75 | 0.25 |
| clean, good food, close to the metro | Little India Lodge | SL02 SL04 SL06 SL12 | 0.25 | 0.50 | 0.25 |
| helpful staff, close to the metro, lift | Hôtel Petit Louvre | PL04 PL07 PL08 PL12 PL15 | 0.80 | 0.80 | 0.60 |
