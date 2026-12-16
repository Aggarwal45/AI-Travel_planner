# Finds the hotel reviews that fit a question best.
# search compares meanings with embeddings. search_bm25 (same words) and
# search_random are only there to check that the embeddings are worth it.
# One review is one chunk: our reviews are one sentence, so there is nothing to split.

import hashlib
import random
import re
from functools import cache

import numpy as np
from rank_bm25 import BM25Okapi

from app import config

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
INDEX_FILE = config.PROJECT_ROOT / ".index" / "reviews.npz"
# Downloaded once (about 90 MB). The default is a temporary folder that Windows may empty.
MODEL_FOLDER = config.PROJECT_ROOT / ".models"

# Words that are in almost every question. Without this list, "is it noisy at night?"
# would match every review with "it" or "at", and the keyword search would look worse than it is.
STOP_WORDS = set("a an and are at can do for from good how i in is it like my of on the there to was we were what where with".split())


@cache  # Loading the model takes a second or more, so we do it once, and only when it is needed.
def get_model():
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_FOLDER))


def embed(texts):
    """Turn every text into a list of 384 numbers (a vector) that stands for its meaning."""
    return np.array(list(get_model().embed(texts)))


def build_index(reviews_by_hotel):
    """Embed every review once and save the vectors. Returns {review id: vector}."""
    reviews = [review for reviews in reviews_by_hotel.values() for review in reviews]
    vectors = embed([review["text"] for review in reviews])
    INDEX_FILE.parent.mkdir(exist_ok=True)
    ids = [review["id"] for review in reviews]
    np.savez(INDEX_FILE, ids=ids, vectors=vectors, fingerprint=fingerprint(reviews_by_hotel))
    return dict(zip(ids, vectors))


def fingerprint(reviews_by_hotel):
    """Changes when a review or the model changes, so we never use old vectors."""
    return hashlib.sha256(f"{MODEL_NAME}{reviews_by_hotel}".encode()).hexdigest()


def load_index(reviews_by_hotel):
    """Return the saved vectors, or build them if they are missing or out of date."""
    if INDEX_FILE.exists():
        with np.load(INDEX_FILE) as saved:
            if str(saved["fingerprint"]) == fingerprint(reviews_by_hotel):
                return dict(zip(saved["ids"].tolist(), saved["vectors"]))
    return build_index(reviews_by_hotel)


def cosine_similarity(query_vector, vectors):
    """1.0 = same direction (same meaning), 0 = unrelated.

    The dot product is also bigger for longer vectors. Dividing by the lengths
    removes that, so only the direction counts.
    """
    lengths = np.linalg.norm(vectors, axis=1) * np.linalg.norm(query_vector)
    return (vectors @ query_vector) / lengths


def best_first(reviews, scores, k):
    """Return the k reviews with the highest scores."""
    order = np.argsort(-np.array(scores), kind="stable")[:k]
    return [{**reviews[i], "score": round(float(scores[i]), 3)} for i in order]


def search(query, reviews, vectors, k=5):
    """Return the k reviews closest in meaning to the query, with their scores."""
    if not reviews:
        return []
    scores = cosine_similarity(embed([query])[0], np.array(vectors))
    return best_first(reviews, scores, k)


def split_wishes(query):
    """Split "quiet, near metro" at the commas."""
    return [wish.strip() for wish in query.split(",") if wish.strip()]


def take_turns(results, k):
    """The best review of each wish first, then the second best of each, and so on."""
    found = {}
    for same_place in zip(*results):
        for review in same_place:
            found.setdefault(review["id"], review)  # A review can fit two wishes. Keep it once.
    return list(found.values())[:k]


def search_each_wish(query, reviews, vectors, k=5):
    """Search every wish on its own.

    One search for all wishes looks for a review that fits a bit of everything, and then
    misses the review that is only about the metro. See eval/results/retrieval.md.
    """
    return take_turns([search(wish, reviews, vectors, k) for wish in split_wishes(query)], k)


def words(text):
    return [word for word in re.findall(r"\w+", text.lower()) if word not in STOP_WORDS]


def search_bm25(query, reviews, k=5):
    """Keyword search: reviews that share words with the query, rare words count more."""
    scores = BM25Okapi([words(review["text"]) for review in reviews]).get_scores(words(query))
    found = best_first(reviews, scores, k)
    # Score 0 means no word in common. Returning those would be guessing.
    return [review for review in found if review["score"] > 0]


def search_random(reviews, k=5, seed=0):
    """k random reviews. The seed makes the result repeatable."""
    return random.Random(seed).sample(reviews, min(k, len(reviews)))
