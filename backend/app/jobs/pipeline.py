"""Pipeline orchestration: which stage runs after which. Owned by the AI-pipeline
engineer (see docs/ARCHITECTURE.md). The ingest stage calls
``after_ingest`` once an upload's pages are stored."""

from uuid import UUID


def after_ingest(firm_id: UUID, upload_id: UUID) -> None:
    """Enqueue classification for a freshly ingested upload. Stub until the
    classify stage lands."""
    return None
