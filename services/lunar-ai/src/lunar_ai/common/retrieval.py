"""Rank fusion shared by Studio and Data Bank retrieval."""


def reciprocal_rank_fusion(dense, lexical, allowed):
    fused = {}
    for name, candidates in (("denseRank", dense), ("lexicalRank", lexical)):
        for rank, identity in enumerate(dict.fromkeys(candidates), 1):
            if identity not in allowed:
                continue
            hit = fused.setdefault(identity, {"chunkId": identity, "score": 0.0})
            hit["score"] += 1 / (60 + rank)
            hit[name] = rank
    return sorted(fused.values(), key=lambda value: (-value["score"], value["chunkId"]))
