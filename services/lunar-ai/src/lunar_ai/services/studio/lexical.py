"""BM25+ candidate ranking with bounded prefix and fuzzy term expansion."""

import math
import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict

from lunar_ai.schemas.studio.retrieval import Chunk


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).lower())
    tokens = []
    for word in words:
        tokens.append(word)
        if any(
            "\u3400" <= char <= "\u9fff" or "\U00020000" <= char <= "\U000323af" for char in word
        ):
            tokens.extend(word)
            tokens.extend(word[index : index + 2] for index in range(len(word) - 1))
    return tokens


class LexicalIndex:
    def __init__(self, chunks: list[Chunk]):
        self.count = len(chunks)
        self.fields = []
        for attribute, boost in (("text", 2.0), ("tag_name", 0.25)):
            postings = defaultdict(list)
            lengths = {}
            for chunk in chunks:
                terms = Counter(tokenize(getattr(chunk, attribute)))
                lengths[chunk.chunk_id] = sum(terms.values())
                for term, frequency in terms.items():
                    postings[term].append((chunk.chunk_id, frequency))
            average = sum(lengths.values()) / max(1, self.count)
            vocabulary = sorted(postings)
            grams = defaultdict(set)
            for term in vocabulary:
                for index in range(len(term) - 1):
                    grams[term[index : index + 2]].add(term)
            self.fields.append((postings, lengths, average or 1, boost, vocabulary, grams))

    def search(self, query: str, limit: int) -> list[str]:
        scores = defaultdict(float)
        for postings, lengths, average, boost, vocabulary, grams in self.fields:
            for term in set(tokenize(query)):
                expansions = {term: 1.0} if term in postings else {}
                position = bisect_left(vocabulary, term)
                for word in vocabulary[position : position + 2000]:
                    if not word.startswith(term):
                        break
                    expansions.setdefault(word, 0.375 * len(term) / len(word))
                distance = min(6, math.floor(len(term) * 0.1 + 0.5))
                if distance:
                    possible = set()
                    for index in range(len(term) - 1):
                        possible.update(grams.get(term[index : index + 2], ()))
                    for word in possible:
                        if word in expansions or abs(len(word) - len(term)) > distance:
                            continue
                        edits = edit_distance(term, word, distance)
                        if edits is not None:
                            expansions[word] = 0.45 * (1 - edits / max(len(term), len(word)))
                for word, weight in expansions.items():
                    matches = postings[word]
                    idf = math.log(1 + (self.count - len(matches) + 0.5) / (len(matches) + 0.5))
                    for chunk_id, frequency in matches:
                        denominator = frequency + 1.2 * (0.3 + 0.7 * lengths[chunk_id] / average)
                        scores[chunk_id] += (
                            weight * boost * idf * (0.5 + frequency * 2.2 / denominator)
                        )
        return sorted(scores, key=lambda key: (-scores[key], key))[:limit]


def edit_distance(left, right, maximum):
    if abs(len(left) - len(right)) > maximum:
        return None
    # Only compute the edit-distance band. Long document tokens must not create
    # a quadratic matrix while serving a small-fuzziness query.
    infinity = maximum + 1
    previous = {index: index for index in range(min(len(right), maximum) + 1)}
    for index, a in enumerate(left, 1):
        current = {0: index} if index <= maximum else {}
        for position in range(max(1, index - maximum), min(len(right), index + maximum) + 1):
            current[position] = min(
                current.get(position - 1, infinity) + 1,
                previous.get(position, infinity) + 1,
                previous.get(position - 1, infinity) + (a != right[position - 1]),
            )
        if min(current.values(), default=infinity) > maximum:
            return None
        previous = current
    distance = previous.get(len(right), infinity)
    return distance if distance <= maximum else None
