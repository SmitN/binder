"""Loading a page's stored PNG and text layer for the LLM stages."""

import logging
from uuid import UUID

from app.models.page import Page
from app.services.storage import ObjectNotFound, Storage, object_key

logger = logging.getLogger(__name__)


def text_layer_key(firm_id: UUID, engagement_id: UUID, page_id: UUID) -> str:
    return object_key(firm_id, engagement_id, "pages", f"{page_id}.txt")


def load_page(storage: Storage, firm_id: UUID, engagement_id: UUID, page: Page) -> tuple[bytes, str]:
    """(png bytes, text layer). A missing object reads as empty: the LLM then sees
    an unreadable page rather than the stage crashing."""
    try:
        image = storage.get_bytes(page.s3_image_key)
    except ObjectNotFound:
        logger.warning("page image missing page_id=%s", page.id)
        image = b""
    try:
        text = storage.get_bytes(text_layer_key(firm_id, engagement_id, page.id)).decode(
            "utf-8", errors="replace"
        )
    except ObjectNotFound:
        text = ""
    return image, text
