"""Authenticated in-app inbox for thesis monitoring alerts."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_company_access
from app.models.thesis import InvestmentThesis
from app.models.thesis_alert import InvestmentThesisAlert
from app.models.thesis_notifications import ThesisAlertNotification
from app.platform.database.session import get_db_session

router = APIRouter(tags=["thesis-notifications"], dependencies=[Depends(require_company_access)])


@router.get("/thesis/companies/{company_id}/notifications")
async def list_thesis_notifications(
    company_id: UUID,
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    user_id = request.state.authenticated_user.id
    rows = (await session.execute(
        select(ThesisAlertNotification, InvestmentThesisAlert)
        .join(InvestmentThesisAlert, InvestmentThesisAlert.id == ThesisAlertNotification.alert_id)
        .join(
            InvestmentThesis,
            (InvestmentThesis.id == ThesisAlertNotification.thesis_id)
            & (InvestmentThesis.company_id == company_id),
        )
        .where(
            ThesisAlertNotification.company_id == company_id,
            ThesisAlertNotification.recipient_user_id == user_id,
            ThesisAlertNotification.status == "SENT",
            InvestmentThesisAlert.thesis_id == ThesisAlertNotification.thesis_id,
        )
        .order_by(ThesisAlertNotification.created_at.desc())
        .limit(limit)
    )).all()
    return {
        "company_id": str(company_id),
        "notifications": [{
            "id": str(receipt.id),
            "alert_id": str(alert.id),
            "thesis_id": str(receipt.thesis_id),
            "summary": alert.summary,
            "alert_type": alert.alert_type,
            "alert_status": alert.status,
            "created_at": receipt.created_at.isoformat(),
            "delivered_at": receipt.delivered_at.isoformat() if receipt.delivered_at else None,
            "read_at": receipt.read_at.isoformat() if receipt.read_at else None,
        } for receipt, alert in rows],
    }


@router.patch("/thesis/companies/{company_id}/notifications/{notification_id}/read")
async def mark_thesis_notification_read(
    company_id: UUID,
    notification_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    receipt = await session.scalar(select(ThesisAlertNotification).where(
        ThesisAlertNotification.id == notification_id,
        ThesisAlertNotification.company_id == company_id,
        ThesisAlertNotification.recipient_user_id == request.state.authenticated_user.id,
        ThesisAlertNotification.status == "SENT",
    ))
    if receipt is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if receipt.read_at is None:
        receipt.read_at = datetime.now(UTC)
        await session.commit()
    return {"id": str(receipt.id), "read_at": receipt.read_at.isoformat()}
