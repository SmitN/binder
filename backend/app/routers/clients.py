"""Clients and their engagements (create). See docs/ARCHITECTURE.md."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.client import Client
from app.repos.clients import create_client, get_client, list_clients
from app.repos.engagements import create_engagement, find_engagement_for_year
from app.schemas.clients import ClientCreate, ClientOut, ClientUpdate
from app.schemas.engagements import EngagementCreate, EngagementOut

router = APIRouter(tags=["clients"])

MIN_TAX_YEAR = 2000


async def _client_or_404(session: AsyncSession, user: CurrentUser, client_id: UUID) -> Client:
    client = await get_client(session, user.firm_id, client_id)
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "client not found")
    return client


@router.post("/clients", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
async def create_client_route(
    body: ClientCreate,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> Client:
    client = await create_client(
        session,
        user.firm_id,
        display_name=body.display_name,
        external_ref=body.external_ref,
        ssn_last4=body.ssn_last4,
    )
    await session.commit()
    return client


@router.get("/clients", response_model=list[ClientOut])
async def list_clients_route(
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[Client]:
    return list(await list_clients(session, user.firm_id))


@router.get("/clients/{client_id}", response_model=ClientOut)
async def get_client_route(
    client_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> Client:
    return await _client_or_404(session, user, client_id)


@router.patch("/clients/{client_id}", response_model=ClientOut)
async def update_client_route(
    client_id: UUID,
    body: ClientUpdate,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> Client:
    client = await _client_or_404(session, user, client_id)
    changes = body.model_dump(exclude_unset=True)
    if "display_name" in changes and changes["display_name"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "display_name cannot be null")
    for key, value in changes.items():
        setattr(client, key, value)
    await session.flush()
    await session.commit()
    return client


@router.post(
    "/clients/{client_id}/engagements",
    response_model=EngagementOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_engagement_route(
    client_id: UUID,
    body: EngagementCreate,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> EngagementOut:
    client = await _client_or_404(session, user, client_id)
    max_year = datetime.now(UTC).year + 1
    if not MIN_TAX_YEAR <= body.tax_year <= max_year:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"tax_year must be between {MIN_TAX_YEAR} and {max_year}",
        )
    if await find_engagement_for_year(session, user.firm_id, client.id, body.tax_year):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "client already has an engagement for that year"
        )
    engagement = await create_engagement(
        session, user.firm_id, client_id=client.id, tax_year=body.tax_year
    )
    await session.commit()
    return EngagementOut(
        id=engagement.id,
        client_id=client.id,
        client_display_name=client.display_name,
        tax_year=engagement.tax_year,
        status=engagement.status,
    )
