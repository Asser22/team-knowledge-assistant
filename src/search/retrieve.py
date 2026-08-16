"""The search path, design doc 9.6 and Appendix B.4.

Order: rewrite the question, apply the privacy filter plus any date filter,
search by meaning and by keyword together, re-rank the candidates, then add the
surrounding conversation.

The privacy filter is a required argument, not an optional one. It is
structurally impossible to call search without it (Phase 4 Step 2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from qdrant_client import QdrantClient, models

from src import config
from src.permissions.filter import permission_filter_with_dates
from src.search import collection, dates, embedder


@dataclass
class RetrievedPiece:
    piece_id: str
    text_for_search: str
    text_for_display: str
    task_id: str
    source_type: str
    timestamp: datetime | None
    author_id: str | None
    task_status: str
    parent_ref: str
    original_ref: str
    score: float = 0.0
    rerank_score: float | None = None
    added_by_expansion: bool = False

    @classmethod
    def from_point(cls, point) -> RetrievedPiece:
        payload = point.payload or {}
        raw_timestamp = payload.get("timestamp")
        return cls(
            piece_id=str(point.id),
            text_for_search=payload.get("text_for_search", ""),
            text_for_display=payload.get("text_for_display", ""),
            task_id=payload.get("task_id", ""),
            source_type=payload.get("source_type", ""),
            timestamp=datetime.fromisoformat(raw_timestamp) if raw_timestamp else None,
            author_id=payload.get("author_id"),
            task_status=payload.get("task_status", ""),
            parent_ref=payload.get("parent_ref", ""),
            original_ref=payload.get("original_ref", ""),
            score=getattr(point, "score", 0.0) or 0.0,
        )


@dataclass
class SearchOutcome:
    pieces: list[RetrievedPiece] = field(default_factory=list)
    queries_used: list[str] = field(default_factory=list)
    date_range: dates.DateRange | None = None
    candidate_piece_ids: list[str] = field(default_factory=list)


def rewrite_question(question: str, history: str = "") -> list[str]:
    """Produce dialect, formal Arabic, and English variants of the question.

    Dialect questions are often short and informal while the content may be
    written more formally or in English, so searching with several versions
    noticeably improves results (design doc 9.6 step 1).
    """
    from src.generate import llm, prompts

    try:
        raw = llm.generate(
            prompts.QUESTION_REWRITING.format(history=history or "(none)", question=question),
            temperature=0.0,
            max_tokens=200,
        )
    except Exception:
        return [question]

    variants = [line.strip() for line in raw.splitlines() if line.strip()]
    # The original always stays in the list; rewriting adds, never replaces.
    seen = {question}
    result = [question]
    for variant in variants:
        cleaned = variant.lstrip("0123456789.-) ").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def search(
    client: QdrantClient,
    question: str,
    user_id: str,
    *,
    history: str = "",
    use_hybrid: bool | None = None,
    use_query_rewriting: bool | None = None,
    use_reranking: bool | None = None,
    use_parent_expansion: bool | None = None,
    use_date_filter: bool | None = None,
    recency_weight: float | None = None,
    today: date | None = None,
    collection_name: str | None = None,
) -> SearchOutcome:
    """Retrieve the pieces that answer the question and that user_id may see.

    user_id is required. It comes from the authenticated session, never from a
    request parameter a client could set.

    Each Phase 5 technique has its own switch, defaulting to the value in
    config.yaml. Phase 5 adds one technique at a time and measures each
    separately, which is only possible if each can be turned off on its own.
    """
    name = collection_name or collection.collection_name()

    if use_hybrid is None:
        use_hybrid = config.get("retrieval", "use_hybrid", default=True)
    if use_query_rewriting is None:
        use_query_rewriting = config.get("retrieval", "use_query_rewriting", default=True)
    if use_reranking is None:
        use_reranking = config.get("retrieval", "use_reranking", default=True)
    if use_parent_expansion is None:
        use_parent_expansion = config.get("retrieval", "use_parent_expansion", default=True)
    if use_date_filter is None:
        use_date_filter = config.get("retrieval", "use_date_filter", default=True)

    date_range = dates.parse_time_expression(question, today=today) if use_date_filter else None

    queries = rewrite_question(question, history) if use_query_rewriting else [question]

    query_filter = permission_filter_with_dates(
        user_id,
        start=date_range.start if date_range else None,
        end=date_range.end if date_range else None,
    )

    candidates: dict[str, RetrievedPiece] = {}
    for query in queries:
        for piece in _hybrid_search(client, query, query_filter, name, use_hybrid=use_hybrid):
            existing = candidates.get(piece.piece_id)
            # The same piece can surface from several query variants; keep the best score.
            if existing is None or piece.score > existing.score:
                candidates[piece.piece_id] = piece

    outcome = SearchOutcome(
        queries_used=queries,
        date_range=date_range,
        candidate_piece_ids=list(candidates.keys()),
    )

    ranked = list(candidates.values())
    final_count = config.get("retrieval", "final_pieces", default=5)

    if use_reranking and ranked:
        scores = embedder.rerank(question, [p.text_for_search for p in ranked])
        for piece, score in zip(ranked, scores, strict=True):
            piece.rerank_score = score
        ranked.sort(key=lambda p: p.rerank_score or 0.0, reverse=True)
    else:
        ranked.sort(key=lambda p: p.score, reverse=True)

    if recency_weight is None:
        recency_weight = config.get("retrieval", "recency_weight", default=0.0)
    if recency_weight:
        ranked = _prefer_recent(ranked, recency_weight, today=today)

    top = ranked[:final_count]

    if use_parent_expansion and top:
        top = _expand_with_surrounding(client, top, query_filter, name)

    outcome.pieces = top
    return outcome


def _prefer_recent(
    pieces: list[RetrievedPiece],
    weight: float,
    today: date | None = None,
    half_life_days: float = 365.0,
) -> list[RetrievedPiece]:
    """Nudge more recent content up the ranking.

    Off by default. Phase 9 Step 3 suggests it as a remedy if metrics drop once the
    full seven years are loaded, where older content can win over the recent content
    the question was actually about.

    It is a tie breaker, not a filter. Relevance is normalised across the candidates
    first, so the weight means "how much of the relevance spread recency may move
    something by", and 0.1 shifts the order only where relevance is close. Without
    that normalisation the weight would be meaningless: RRF fusion scores and
    cross-encoder scores live on completely different scales, and the re-ranker
    returns values around 0.08, so a raw weight of 0.1 would swamp relevance
    entirely rather than nudging it.

    Whether it helps must be measured like any other change. A question about what
    was agreed two years ago is made worse by this, so read the per category results
    rather than only the overall score.
    """
    if not pieces:
        return pieces

    reference = datetime.combine(today or date.today(), datetime.min.time())

    def relevance_of(piece: RetrievedPiece) -> float:
        return piece.rerank_score if piece.rerank_score is not None else piece.score

    scores = [relevance_of(p) for p in pieces]
    lowest, highest = min(scores), max(scores)
    spread = highest - lowest

    def normalised(piece: RetrievedPiece) -> float:
        # Every candidate scored the same, so relevance cannot separate them and
        # recency decides outright. That is the intended behaviour for a tie breaker.
        if spread <= 0:
            return 1.0
        return (relevance_of(piece) - lowest) / spread

    def combined(piece: RetrievedPiece) -> float:
        if piece.timestamp is None:
            return normalised(piece)

        timestamp = piece.timestamp.replace(tzinfo=None)
        age_days = max(0.0, (reference - timestamp).days)
        # Halves every half_life_days, so recency decays smoothly rather than
        # cutting off at an arbitrary date.
        recency = 0.5 ** (age_days / half_life_days)
        return normalised(piece) + weight * recency

    return sorted(pieces, key=combined, reverse=True)


def _hybrid_search(
    client: QdrantClient,
    query: str,
    query_filter: models.Filter,
    collection_name: str,
    use_hybrid: bool = True,
) -> list[RetrievedPiece]:
    """Meaning based and keyword based search run together, fused with RRF.

    Meaning search finds content phrased differently; keyword search finds exact
    names, task numbers, and English technical terms. Both weaknesses are real in
    our data, so both run by default (design doc 9.4).

    With use_hybrid false only the meaning based half runs. That is the baseline
    Phase 5 improvement 1 is measured against, not a mode to run in production.
    """
    embedding = embedder.embed_one(query)
    dense_limit = config.get("retrieval", "dense_limit", default=40)
    sparse_limit = config.get("retrieval", "sparse_limit", default=40)
    candidate_limit = config.get("retrieval", "candidates_for_rerank", default=20)

    # How hard the index looks before settling. Left to its default, the graph search
    # explores a small neighbourhood, and with a restrictive permission filter the
    # part it explores varies between calls: the same question returned a matching
    # record in three runs out of five. Retrieval that is not repeatable makes every
    # measurement noisy, and an improvement of a few points indistinguishable from
    # the noise. Searching harder costs milliseconds at this scale and settles it.
    search_params = models.SearchParams(
        hnsw_ef=config.get("retrieval", "search_ef", default=256)
    )

    if not use_hybrid:
        response = client.query_points(
            collection_name=collection_name,
            query=embedding.dense,
            using="dense",
            query_filter=query_filter,
            limit=candidate_limit,
            search_params=search_params,
            with_payload=True,
        )
        return [RetrievedPiece.from_point(point) for point in response.points]

    # The two halves are fetched separately and fused here rather than by Qdrant.
    # Each half is perfectly repeatable on its own; Qdrant's own RRF was not. Most
    # documents appear in only one of the two lists, so their fused scores are equal,
    # and the tie-break at the top-k boundary decided different documents on
    # different calls — the same question returned a matching record in three runs
    # out of five. Fusing here lets the tie-break be defined instead of incidental.
    dense_hits = client.query_points(
        collection_name=collection_name,
        query=embedding.dense,
        using="dense",
        query_filter=query_filter,
        limit=dense_limit,
        search_params=search_params,
        with_payload=True,
    ).points
    sparse_hits = client.query_points(
        collection_name=collection_name,
        query=models.SparseVector(
            indices=list(embedding.sparse.keys()),
            values=list(embedding.sparse.values()),
        ),
        using="sparse",
        query_filter=query_filter,
        limit=sparse_limit,
        with_payload=True,
    ).points

    return _fuse_rrf(dense_hits, sparse_hits, candidate_limit)


# The constant from the reciprocal rank fusion paper, and what Qdrant uses. It damps
# the difference between the top few ranks so one confident list cannot dominate.
RRF_K = 60


def _fuse_rrf(dense_hits, sparse_hits, limit: int) -> list[RetrievedPiece]:
    """Reciprocal rank fusion with a defined tie-break.

    Ties are the normal case, not the exception: a document found by only one of the
    two searches scores 1/(k+rank) from that one alone, so any two documents at the
    same rank in different lists score identically. Breaking those ties by piece id
    is arbitrary but fixed, which is the property that matters — the same question
    must return the same records every time, or no measurement can be compared with
    another.
    """
    scores: dict[str, float] = {}
    points: dict[str, object] = {}

    for hits in (dense_hits, sparse_hits):
        for rank, point in enumerate(hits):
            key = str(point.id)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
            points.setdefault(key, point)

    ordered = sorted(scores, key=lambda key: (-scores[key], key))[:limit]

    fused = []
    for key in ordered:
        piece = RetrievedPiece.from_point(points[key])
        piece.score = scores[key]
        fused.append(piece)
    return fused


def _expand_with_surrounding(
    client: QdrantClient,
    pieces: list[RetrievedPiece],
    query_filter: models.Filter,
    collection_name: str,
) -> list[RetrievedPiece]:
    """Add the pieces immediately before and after each chat piece from the same task.

    Precise searching with complete context at the same time (design doc 8.3).
    The permission filter is re-applied here; expansion must never widen access.
    """
    each_side = config.get("retrieval", "parent_pieces_each_side", default=1)
    if each_side < 1:
        return pieces

    known = {p.piece_id for p in pieces}
    expanded = list(pieces)

    for piece in pieces:
        if piece.source_type != "chat" or not piece.parent_ref:
            continue

        prefix, _, index_text = piece.parent_ref.rpartition(":")
        if not index_text.isdigit():
            continue
        index = int(index_text)

        wanted_refs = [
            f"{prefix}:{i}"
            for i in range(index - each_side, index + each_side + 1)
            if i >= 0 and i != index
        ]
        if not wanted_refs:
            continue

        neighbours, _ = client.scroll(
            collection_name=collection_name,
            scroll_filter=models.Filter(
                must=[
                    query_filter,
                    models.FieldCondition(key="parent_ref", match=models.MatchAny(any=wanted_refs)),
                ]
            ),
            limit=len(wanted_refs),
            with_payload=True,
        )

        for point in neighbours:
            neighbour = RetrievedPiece.from_point(point)
            if neighbour.piece_id not in known:
                known.add(neighbour.piece_id)
                neighbour.added_by_expansion = True
                expanded.append(neighbour)

    return expanded
