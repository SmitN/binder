"""Pipeline orchestration: which stage runs after which.

ingest -> classify -> assemble -> extract -> validate, one RQ job per stage per
upload. Each ``<stage>_job`` entrypoint calls the matching ``after_<stage>`` once its
work is committed. Job modules are imported lazily because they import this one.
Always enqueue through the module (``queue.enqueue``) so tests can swap it."""

from uuid import UUID

from app import queue


def after_ingest(firm_id: UUID, upload_id: UUID) -> None:
    from app.jobs import classify

    queue.enqueue(classify.classify_job, str(firm_id), str(upload_id))


def after_classify(firm_id: UUID, upload_id: UUID) -> None:
    from app.jobs import assemble

    queue.enqueue(assemble.assemble_job, str(firm_id), str(upload_id))


def after_manual_reclassify(firm_id: UUID, upload_id: UUID) -> None:
    """For the pages API: after a human changes a page's doc_type, re-run
    assemble -> extract -> validate for its upload. Documents whose page set (and
    type) are unchanged, and any document a human has worked on, are kept."""
    from app.jobs import assemble

    queue.enqueue(assemble.assemble_job, str(firm_id), str(upload_id))


def after_assemble(firm_id: UUID, upload_id: UUID) -> None:
    from app.jobs import extract

    queue.enqueue(extract.extract_job, str(firm_id), str(upload_id))


def after_extract(firm_id: UUID, upload_id: UUID) -> None:
    from app.jobs import validate

    queue.enqueue(validate.validate_job, str(firm_id), str(upload_id))


def enqueue_extract_document(firm_id: UUID, document_id: UUID) -> None:
    """For the review API: re-extract one document (after a doc_type change that
    dropped its fields and reset it to ``classified``), then re-validate."""
    from app.jobs import extract

    queue.enqueue(extract.extract_document_job, str(firm_id), str(document_id))
