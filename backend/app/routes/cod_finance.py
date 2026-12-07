"""COD cash handover, reconciliation, commission rules, append-only seller ledger, and settlement payout routes."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.middleware.auth import require_permissions, require_seller
from app.models import (
    CashHandover,
    CodCollection,
    CommissionRule,
    Order,
    Payment,
    Seller,
    SellerLedgerEntry,
    SellerOrder,
    SellerSettlement,
    SettlementItem,
    User,
)
from app.services.rbac_service import create_notification, log_audit

router = APIRouter(tags=["COD & Marketplace Finance"])

TWO_PLACES = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _gen_ref(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:6].upper()}"


def _get_seller_ledger_balance(db: Session, seller_id: int) -> Decimal:
    last_entry = db.scalar(
        select(SellerLedgerEntry)
        .where(SellerLedgerEntry.seller_id == seller_id)
        .order_by(SellerLedgerEntry.id.desc())
        .limit(1)
    )
    return Decimal(last_entry.balance_after) if last_entry else Decimal("0.00")


def _append_ledger_entry(
    db: Session,
    *,
    seller_id: int,
    entry_type: str,
    direction: str,
    amount: Decimal,
    reference_code: str,
    description: str,
    created_by: int,
    seller_order_id: Optional[int] = None,
    settlement_id: Optional[int] = None,
) -> SellerLedgerEntry:
    """Append an immutable entry to the seller financial ledger (never update or delete)."""
    current_balance = _get_seller_ledger_balance(db, seller_id)
    amt = _q2(amount)
    new_balance = _q2(current_balance + amt) if direction == "credit" else _q2(current_balance - amt)
    entry = SellerLedgerEntry(
        seller_id=seller_id,
        seller_order_id=seller_order_id,
        settlement_id=settlement_id,
        entry_type=entry_type,
        direction=direction,
        amount=amt,
        balance_after=new_balance,
        reference_code=reference_code,
        description=description,
        created_by=created_by,
    )
    db.add(entry)
    db.flush()
    return entry


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class CashHandoverCreateRequest(BaseModel):
    cod_collection_ids: list[int] = Field(min_length=1)
    handed_over_amount: Decimal = Field(ge=0)
    notes: Optional[str] = None


class CashHandoverOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    handover_number: str
    delivery_agent_id: int
    received_by_admin_id: Optional[int] = None
    expected_amount: Decimal
    handed_over_amount: Decimal
    variance_amount: Decimal
    status: str
    notes: Optional[str] = None
    handed_over_at: datetime
    verified_at: Optional[datetime] = None


class CodCollectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    parent_order_id: int
    seller_order_id: int
    shipment_id: Optional[int] = None
    handover_id: Optional[int] = None
    expected_amount: Decimal
    collected_amount: Decimal
    variance_amount: Decimal
    status: str
    collected_by: Optional[int] = None
    collected_at: Optional[datetime] = None
    reconciled_by: Optional[int] = None
    reconciled_at: Optional[datetime] = None
    notes: Optional[str] = None


class CodReconcileRequest(BaseModel):
    verified_amount: Optional[Decimal] = Field(default=None, ge=0)
    notes: Optional[str] = None


class CommissionRuleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scope: str = Field(default="global")
    category_id: Optional[int] = None
    seller_id: Optional[int] = None
    rate_percent: Decimal = Field(ge=0, le=100)


class CommissionRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    scope: str
    category_id: Optional[int] = None
    seller_id: Optional[int] = None
    rate_percent: Decimal
    is_active: bool
    created_at: datetime


class LedgerEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    seller_id: int
    seller_order_id: Optional[int] = None
    settlement_id: Optional[int] = None
    entry_type: str
    direction: str
    amount: Decimal
    balance_after: Decimal
    reference_code: str
    description: Optional[str] = None
    created_at: datetime


class SettlementCreateRequest(BaseModel):
    seller_id: int
    seller_order_ids: Optional[list[int]] = None
    payout_method: str = Field(default="bank_transfer", max_length=50)
    notes: Optional[str] = None


class SettlementPayRequest(BaseModel):
    payout_reference: str = Field(min_length=2, max_length=120)
    payout_method: Optional[str] = Field(default=None, max_length=50)
    notes: Optional[str] = None


class SettlementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    settlement_number: str
    seller_id: int
    gross_amount: Decimal
    commission_amount: Decimal
    adjustments_amount: Decimal
    net_payout_amount: Decimal
    status: str
    payout_method: Optional[str] = None
    payout_reference: Optional[str] = None
    processed_at: Optional[datetime] = None
    notes: Optional[str] = None
    created_at: datetime


# ---------------------------------------------------------------------------
# 1. Cash Handover (Delivery Staff / Seller Courier -> Admin Finance)
# ---------------------------------------------------------------------------


@router.post("/api/cod/handovers", response_model=CashHandoverOut, status_code=status.HTTP_201_CREATED)
def submit_cash_handover(
    payload: CashHandoverCreateRequest,
    current_user: User = Depends(require_permissions("cod:handover")),
    db: Session = Depends(get_db),
):
    """Submit collected COD cash for finance verification, recording any shortage/overage variance."""
    collections = list(
        db.scalars(
            select(CodCollection)
            .options(joinedload(CodCollection.seller_order))
            .where(CodCollection.id.in_(payload.cod_collection_ids))
            .with_for_update(of=CodCollection)
        ).all()
    )
    if len(collections) != len(set(payload.cod_collection_ids)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more COD collection records not found.")

    expected_total = Decimal("0.00")
    for c in collections:
        if c.status != "collected":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"COD collection #{c.id} must be in 'collected' status before handover (current: {c.status}).",
            )
        expected_total += Decimal(c.collected_amount)

    expected_total = _q2(expected_total)
    handed_amt = _q2(payload.handed_over_amount)
    variance = _q2(handed_amt - expected_total)

    handover = CashHandover(
        handover_number=_gen_ref("HND"),
        delivery_agent_id=current_user.id,
        expected_amount=expected_total,
        handed_over_amount=handed_amt,
        variance_amount=variance,
        status="pending",
        notes=payload.notes,
        handed_over_at=datetime.now(timezone.utc),
    )
    db.add(handover)
    db.flush()

    for c in collections:
        c.handover_id = handover.id
        c.status = "handed_over"
        if c.seller_order:
            c.seller_order.payment_collection_status = "handed_over"

    log_audit(
        db,
        actor_id=current_user.id,
        action="cod.handover.submitted",
        entity_type="cash_handover",
        entity_id=handover.id,
        details={
            "handover_number": handover.handover_number,
            "expected": str(expected_total),
            "handed_over": str(handed_amt),
            "variance": str(variance),
        },
    )
    db.commit()
    db.refresh(handover)
    return handover


@router.get("/api/cod/handovers", response_model=list[CashHandoverOut])
def list_my_handovers(
    current_user: User = Depends(require_permissions("cod:handover")),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            select(CashHandover)
            .where(CashHandover.delivery_agent_id == current_user.id)
            .order_by(CashHandover.created_at.desc())
        ).all()
    )


# ---------------------------------------------------------------------------
# 2. Admin COD Monitoring, Handover Verification & Reconciliation
# ---------------------------------------------------------------------------


@router.get("/api/admin/cod/collections", response_model=list[CodCollectionOut])
def admin_list_cod_collections(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_permissions("cod:reconcile")),
    db: Session = Depends(get_db),
):
    stmt = select(CodCollection).order_by(CodCollection.created_at.desc(), CodCollection.id.desc())
    if status_filter:
        stmt = stmt.where(CodCollection.status == status_filter)
    return list(db.scalars(stmt).all())


@router.get("/api/admin/cod/handovers", response_model=list[CashHandoverOut])
def admin_list_cash_handovers(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_permissions("cod:reconcile")),
    db: Session = Depends(get_db),
):
    stmt = select(CashHandover).order_by(CashHandover.created_at.desc(), CashHandover.id.desc())
    if status_filter:
        stmt = stmt.where(CashHandover.status == status_filter)
    return list(db.scalars(stmt).all())


@router.post("/api/admin/cod/handovers/{handover_id}/verify", response_model=CashHandoverOut)
def admin_verify_cash_handover(
    handover_id: int,
    dispute: bool = False,
    notes: Optional[str] = None,
    current_user: User = Depends(require_permissions("cod:reconcile")),
    db: Session = Depends(get_db),
):
    """Verify (or dispute) a delivery agent's cash handover batch."""
    handover = db.get(CashHandover, handover_id)
    if not handover:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cash handover not found.")
    handover.received_by_admin_id = current_user.id
    handover.verified_at = datetime.now(timezone.utc)
    handover.status = "disputed" if dispute else "verified"
    if notes:
        handover.notes = notes
    log_audit(
        db,
        actor_id=current_user.id,
        action="cod.handover.verified" if not dispute else "cod.handover.disputed",
        entity_type="cash_handover",
        entity_id=handover.id,
        details={"variance": str(handover.variance_amount)},
    )
    db.commit()
    db.refresh(handover)
    return handover


@router.post("/api/admin/cod/reconcile/{cod_collection_id}", response_model=CodCollectionOut)
def admin_reconcile_cod(
    cod_collection_id: int,
    payload: Optional[CodReconcileRequest] = None,
    current_user: User = Depends(require_permissions("cod:reconcile")),
    db: Session = Depends(get_db),
):
    """Reconcile a collected/handed-over COD record and append immutable credit/commission entries to seller ledger."""
    cod = db.scalar(
        select(CodCollection)
        .options(joinedload(CodCollection.seller_order).joinedload(SellerOrder.seller))
        .where(CodCollection.id == cod_collection_id)
        .with_for_update(of=CodCollection)
    )
    if not cod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="COD collection record not found.")
    if cod.status == "reconciled":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="COD collection is already reconciled.")
    if cod.status not in {"collected", "handed_over"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"COD must be collected or handed over before reconciliation (current: {cod.status}).",
        )

    so = cod.seller_order
    if payload and payload.verified_amount is not None:
        cod.collected_amount = _q2(payload.verified_amount)
        cod.variance_amount = _q2(cod.collected_amount - cod.expected_amount)
    if payload and payload.notes:
        cod.notes = payload.notes

    now = datetime.now(timezone.utc)
    cod.status = "reconciled"
    cod.reconciled_by = current_user.id
    cod.reconciled_at = now

    so.payment_collection_status = "reconciled"
    so.settlement_status = "eligible"

    # Append immutable ledger entries: 1) Credit gross COD sale, 2) Debit platform commission
    _append_ledger_entry(
        db,
        seller_id=so.seller_id,
        seller_order_id=so.id,
        entry_type="credit_cod_sale",
        direction="credit",
        amount=cod.collected_amount,
        reference_code=so.seller_order_number,
        description=f"Reconciled COD collection for {so.seller_order_number}",
        created_by=current_user.id,
    )
    if so.commission_amount > Decimal("0.00"):
        _append_ledger_entry(
            db,
            seller_id=so.seller_id,
            seller_order_id=so.id,
            entry_type="debit_commission",
            direction="debit",
            amount=so.commission_amount,
            reference_code=so.seller_order_number,
            description=f"Platform commission ({so.commission_rate}%) for {so.seller_order_number}",
            created_by=current_user.id,
        )

    # Check if all seller orders of parent order are reconciled -> update parent payment_status
    siblings = list(db.scalars(select(SellerOrder).where(SellerOrder.parent_order_id == so.parent_order_id)).all())
    if siblings and all(s.payment_collection_status == "reconciled" or s.status == "cancelled" for s in siblings):
        parent = db.get(Order, so.parent_order_id)
        if parent:
            parent.payment_status = "paid"
            for pmt in db.scalars(select(Payment).where(Payment.order_id == parent.id)).all():
                pmt.status = "completed"
                pmt.paid_at = now

    log_audit(
        db,
        actor_id=current_user.id,
        action="cod.reconciled",
        entity_type="cod_collection",
        entity_id=cod.id,
        details={
            "seller_order": so.seller_order_number,
            "collected": str(cod.collected_amount),
            "variance": str(cod.variance_amount),
            "commission": str(so.commission_amount),
        },
    )
    db.commit()
    db.refresh(cod)
    return cod


# ---------------------------------------------------------------------------
# 3. Commission Rules Management
# ---------------------------------------------------------------------------


@router.get("/api/admin/commissions", response_model=list[CommissionRuleOut])
def admin_list_commissions(
    _: User = Depends(require_permissions("commissions:manage")),
    db: Session = Depends(get_db),
):
    return list(db.scalars(select(CommissionRule).order_by(CommissionRule.scope.asc(), CommissionRule.id.desc())).all())


@router.post("/api/admin/commissions", response_model=CommissionRuleOut, status_code=status.HTTP_201_CREATED)
def admin_create_commission(
    payload: CommissionRuleCreateRequest,
    current_user: User = Depends(require_permissions("commissions:manage")),
    db: Session = Depends(get_db),
):
    if payload.scope not in {"global", "category", "seller"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Scope must be global, category, or seller.")
    if payload.scope == "category" and not payload.category_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="category_id required for category scope.")
    if payload.scope == "seller" and not payload.seller_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="seller_id required for seller scope.")

    rule = CommissionRule(
        name=payload.name.strip(),
        scope=payload.scope,
        category_id=payload.category_id,
        seller_id=payload.seller_id,
        rate_percent=payload.rate_percent,
        is_active=True,
    )
    db.add(rule)
    log_audit(
        db,
        actor_id=current_user.id,
        action="commission_rule.created",
        entity_type="commission_rule",
        entity_id=payload.scope,
        details={"rate_percent": str(payload.rate_percent), "name": payload.name},
    )
    db.commit()
    db.refresh(rule)
    return rule


# ---------------------------------------------------------------------------
# 4. Seller Ledger & Settlements (Admin + Seller)
# ---------------------------------------------------------------------------


@router.get("/api/seller/ledger", response_model=dict)
def seller_get_ledger(
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    """View own append-only seller financial ledger and current net payable balance."""
    _, seller = seller_ctx
    entries = list(
        db.scalars(
            select(SellerLedgerEntry)
            .where(SellerLedgerEntry.seller_id == seller.id)
            .order_by(SellerLedgerEntry.id.desc())
        ).all()
    )
    balance = Decimal(entries[0].balance_after) if entries else Decimal("0.00")
    return {
        "seller_id": seller.id,
        "current_balance": str(_q2(balance)),
        "entries": [LedgerEntryOut.model_validate(e) for e in entries],
    }


@router.get("/api/seller/settlements", response_model=list[SettlementOut])
def seller_list_settlements(
    seller_ctx: tuple[User, Seller] = Depends(require_seller),
    db: Session = Depends(get_db),
):
    _, seller = seller_ctx
    return list(
        db.scalars(
            select(SellerSettlement)
            .where(SellerSettlement.seller_id == seller.id)
            .order_by(SellerSettlement.created_at.desc())
        ).all()
    )


@router.get("/api/admin/ledger", response_model=list[LedgerEntryOut])
def admin_list_ledger(
    seller_id: Optional[int] = None,
    _: User = Depends(require_permissions("ledger:read_all")),
    db: Session = Depends(get_db),
):
    stmt = select(SellerLedgerEntry).order_by(SellerLedgerEntry.id.desc()).limit(200)
    if seller_id is not None:
        stmt = stmt.where(SellerLedgerEntry.seller_id == seller_id)
    return list(db.scalars(stmt).all())


@router.get("/api/admin/settlements", response_model=list[SettlementOut])
def admin_list_settlements(
    seller_id: Optional[int] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_permissions("settlements:manage")),
    db: Session = Depends(get_db),
):
    stmt = select(SellerSettlement).order_by(SellerSettlement.created_at.desc())
    if seller_id is not None:
        stmt = stmt.where(SellerSettlement.seller_id == seller_id)
    if status_filter:
        stmt = stmt.where(SellerSettlement.status == status_filter)
    return list(db.scalars(stmt).all())


@router.post("/api/admin/settlements", response_model=SettlementOut, status_code=status.HTTP_201_CREATED)
def admin_create_settlement(
    payload: SettlementCreateRequest,
    current_user: User = Depends(require_permissions("settlements:manage")),
    db: Session = Depends(get_db),
):
    """Create a seller settlement batch from reconciled, eligible seller orders."""
    seller = db.get(Seller, payload.seller_id)
    if not seller:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller not found.")

    stmt = (
        select(SellerOrder)
        .where(
            SellerOrder.seller_id == seller.id,
            SellerOrder.payment_collection_status == "reconciled",
            SellerOrder.settlement_status == "eligible",
        )
        .with_for_update()
    )
    if payload.seller_order_ids:
        stmt = stmt.where(SellerOrder.id.in_(payload.seller_order_ids))

    eligible_orders = list(db.scalars(stmt).all())
    if not eligible_orders:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No reconciled, settlement-eligible seller orders found for this seller.",
        )

    gross = _q2(sum((Decimal(o.cod_amount) for o in eligible_orders), Decimal("0.00")))
    commission = _q2(sum((Decimal(o.commission_amount) for o in eligible_orders), Decimal("0.00")))
    net_payout = _q2(max(Decimal("0.00"), gross - commission))

    settlement = SellerSettlement(
        settlement_number=_gen_ref("STL"),
        seller_id=seller.id,
        gross_amount=gross,
        commission_amount=commission,
        adjustments_amount=Decimal("0.00"),
        net_payout_amount=net_payout,
        status="pending",
        payout_method=payload.payout_method,
        notes=payload.notes,
    )
    db.add(settlement)
    db.flush()

    for so in eligible_orders:
        db.add(
            SettlementItem(
                settlement_id=settlement.id,
                seller_order_id=so.id,
                gross_amount=so.cod_amount,
                commission_amount=so.commission_amount,
                net_amount=so.seller_net_amount,
            )
        )

    log_audit(
        db,
        actor_id=current_user.id,
        action="settlement.created",
        entity_type="seller_settlement",
        entity_id=settlement.id,
        details={"seller_id": seller.id, "net_payout": str(net_payout), "order_count": len(eligible_orders)},
    )
    db.commit()
    db.refresh(settlement)
    return settlement


@router.post("/api/admin/settlements/{settlement_id}/pay", response_model=SettlementOut)
def admin_pay_settlement(
    settlement_id: int,
    payload: SettlementPayRequest,
    current_user: User = Depends(require_permissions("settlements:manage")),
    db: Session = Depends(get_db),
):
    """Mark a seller settlement as paid, append debit_payout to seller ledger, and mark seller orders settled."""
    settlement = db.scalar(
        select(SellerSettlement)
        .options(joinedload(SellerSettlement.items).joinedload(SettlementItem.seller_order), joinedload(SellerSettlement.seller))
        .where(SellerSettlement.id == settlement_id)
        .with_for_update(of=SellerSettlement)
    )
    if not settlement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settlement not found.")
    if settlement.status == "paid":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Settlement is already paid.")

    settlement.status = "paid"
    settlement.payout_reference = payload.payout_reference.strip()
    if payload.payout_method:
        settlement.payout_method = payload.payout_method.strip()
    if payload.notes:
        settlement.notes = payload.notes
    settlement.processed_by = current_user.id
    settlement.processed_at = datetime.now(timezone.utc)

    for item in settlement.items:
        if item.seller_order:
            item.seller_order.settlement_status = "settled"

    _append_ledger_entry(
        db,
        seller_id=settlement.seller_id,
        settlement_id=settlement.id,
        entry_type="debit_payout",
        direction="debit",
        amount=settlement.net_payout_amount,
        reference_code=settlement.settlement_number,
        description=f"Seller payout {settlement.settlement_number} (Ref: {settlement.payout_reference})",
        created_by=current_user.id,
    )

    if settlement.seller:
        create_notification(
            db,
            user_id=settlement.seller.user_id,
            title="Settlement Payout Processed",
            message=f"Payout {settlement.settlement_number} of ${settlement.net_payout_amount:.2f} has been paid (Ref: {settlement.payout_reference}).",
            notification_type="success",
            link_url="/seller/finance.html",
        )
    log_audit(
        db,
        actor_id=current_user.id,
        action="settlement.paid",
        entity_type="seller_settlement",
        entity_id=settlement.id,
        details={"payout_reference": settlement.payout_reference, "amount": str(settlement.net_payout_amount)},
    )
    db.commit()
    db.refresh(settlement)
    return settlement
