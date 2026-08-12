"""Qdrant collection setup, Appendix B.

Both vector types are created because BGE-M3 produces both dense and sparse
representations. Payload indexes on the permission fields are created before any
data is loaded, since filtered searches degrade badly without them as data grows.
"""

from __future__ import annotations

from qdrant_client import QdrantClient, models

from src import config

DENSE_VECTOR_SIZE = 1024  # BGE-M3 dense dimension

PAYLOAD_INDEXES: list[tuple[str, models.PayloadSchemaType]] = [
    ("creator_id", models.PayloadSchemaType.KEYWORD),
    ("assignee_ids", models.PayloadSchemaType.KEYWORD),
    ("task_id", models.PayloadSchemaType.KEYWORD),
    ("source_type", models.PayloadSchemaType.KEYWORD),
    ("timestamp", models.PayloadSchemaType.DATETIME),
]


def get_client(url: str | None = None) -> QdrantClient:
    return QdrantClient(url=url or config.get("qdrant", "url"))


def collection_name() -> str:
    return config.get("qdrant", "collection")


def create_collection(
    client: QdrantClient,
    name: str | None = None,
    recreate: bool = False,
) -> str:
    name = name or collection_name()

    if client.collection_exists(name):
        if not recreate:
            return name
        client.delete_collection(name)

    client.create_collection(
        collection_name=name,
        vectors_config={
            "dense": models.VectorParams(
                size=DENSE_VECTOR_SIZE,
                distance=models.Distance.COSINE,
            )
        },
        sparse_vectors_config={
            # The IDF modifier is required for keyword scoring to work correctly.
            "sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)
        },
    )

    create_payload_indexes(client, name)
    return name


def create_payload_indexes(client: QdrantClient, name: str | None = None) -> None:
    name = name or collection_name()
    for field, schema in PAYLOAD_INDEXES:
        client.create_payload_index(
            collection_name=name,
            field_name=field,
            field_schema=schema,
        )


def indexed_piece_count(client: QdrantClient, name: str | None = None) -> int:
    name = name or collection_name()
    if not client.collection_exists(name):
        return 0
    return client.count(collection_name=name, exact=True).count
