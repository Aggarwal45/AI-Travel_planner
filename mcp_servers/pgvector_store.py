# The same review search as in retrieval.py, but done by Postgres with the pgvector extension.
# The vectors are saved in the table review_embeddings, and one SQL query finds the closest ones.
# hotels_server.py uses this if DATABASE_URL is set, and NumPy otherwise.

import psycopg

from app import config
from mcp_servers import retrieval

# vector(384): our model makes 384 numbers for every text.
# The index on hotel is enough, because we only compare the 16 reviews of one hotel. For many
# thousands per hotel, pgvector has a faster index (HNSW), but that one can miss a result.
CREATE_TABLE = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS review_embeddings (
    review_id TEXT PRIMARY KEY,
    hotel TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS review_embeddings_hotel ON review_embeddings (lower(hotel));
"""

# <=> is the cosine distance: 0 = same direction. 1 minus the distance is our similarity.
SEARCH = """
SELECT review_id, text, 1 - (embedding <=> %(query)s::vector) AS score
FROM review_embeddings
WHERE lower(hotel) = lower(%(hotel)s)
ORDER BY embedding <=> %(query)s::vector, review_id
LIMIT %(k)s
"""


def connect():
    return psycopg.connect(config.DATABASE_URL, connect_timeout=3)


def as_text(vector):
    """pgvector reads a vector as text: [0.1,0.2,...]"""
    return "[" + ",".join(str(float(number)) for number in vector) + "]"


def save_reviews(connection, reviews_by_hotel):
    """Save all reviews with their vectors, but only if they are missing or have changed."""
    # Two programs could start at the same moment. The second one waits here for the first.
    connection.execute("SELECT pg_advisory_xact_lock(1)")
    connection.execute(CREATE_TABLE)
    version = retrieval.fingerprint(reviews_by_hotel)
    total = sum(len(reviews) for reviews in reviews_by_hotel.values())
    saved = connection.execute(
        "SELECT count(*) FROM review_embeddings WHERE version = %s", [version]
    ).fetchone()[0]
    if saved == total:
        return

    vectors = retrieval.load_index(reviews_by_hotel)
    connection.execute("DELETE FROM review_embeddings")
    for hotel, reviews in reviews_by_hotel.items():
        for review in reviews:
            # %s keeps the values separate from the SQL, so a review cannot contain SQL commands.
            connection.execute(
                "INSERT INTO review_embeddings VALUES (%s, %s, %s, %s::vector, %s)",
                [review["id"], hotel, review["text"], as_text(vectors[review["id"]]), version],
            )


def search(connection, query, hotel, k=5):
    """Return the k reviews of this hotel closest in meaning to the query."""
    query_vector = as_text(retrieval.embed([query])[0])
    rows = connection.execute(SEARCH, {"query": query_vector, "hotel": hotel.strip(), "k": k}).fetchall()
    return [{"id": review_id, "text": text, "score": round(score, 3)} for review_id, text, score in rows]


def search_each_wish(connection, query, hotel, k=5):
    return retrieval.take_turns([search(connection, wish, hotel, k) for wish in retrieval.split_wishes(query)], k)
