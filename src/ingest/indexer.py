"""Embedding and indexing, Phase 2 Step 6.

Pieces are upserted by their stable piece_id, so re-running ingestion updates
existing pieces rather than duplicating content.
"""

from __future__ import annotations

from qdrant_client import QdrantClient, models

from src.models import ContentPiece
from src.search import collection, embedder

BATCH_SIZE = 16


def piece_payload(piece: ContentPiece) -> dict:
    return {
        "text_for_search": piece.text_for_search,
        "text_for_display": piece.text_for_display,
        "source_type": piece.source_type,
        "task_id": piece.task_id,
        "creator_id": piece.creator_id,
        "assignee_ids": piece.assignee_ids,
        "timestamp": piece.timestamp.isoformat(),
        "author_id": piece.author_id,
        "task_status": piece.task_status,
        "parent_ref": piece.parent_ref,
        "original_ref": piece.original_ref,
        "message_ids": piece.message_ids,
        "confidence": piece.confidence,
        "ingested_at": piece.ingested_at.isoformat(),
    }


def index_pieces(
    client: QdrantClient,
    pieces: list[ContentPiece],
    collection_name: str | None = None,
) -> int:
    """Embed and upsert pieces. Returns the number indexed."""
    if not pieces:
        return 0

    name = collection_name or collection.collection_name()
    indexed = 0

    for start in range(0, len(pieces), BATCH_SIZE):
        batch = pieces[start : start + BATCH_SIZE]
        embeddings = embedder.embed([p.text_for_search for p in batch])

        points = [
            models.PointStruct(
                id=piece.piece_id,
                vector={
                    "dense": embedding.dense,
                    "sparse": models.SparseVector(
                        indices=list(embedding.sparse.keys()),
                        values=list(embedding.sparse.values()),
                    ),
                },
                payload=piece_payload(piece),
            )
            for piece, embedding in zip(batch, embeddings, strict=True)
        ]

        client.upsert(collection_name=name, points=points, wait=True)
        indexed += len(points)

    return indexed
