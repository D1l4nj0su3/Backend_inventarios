import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, JSONType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TasaCambio(Base):
    __tablename__ = "tasas_cambio"
    __table_args__ = (
        CheckConstraint("valor > 0", name="ck_tasas_cambio_valor_pos"),
        Index("idx_tasa_activa_lookup", "empresa_id", "sucursal_id", "activa"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    empresa_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("empresas.id"), nullable=False
    )
    sucursal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sucursales.id"), nullable=True
    )
    moneda_origen: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    moneda_destino: Mapped[str] = mapped_column(String(10), nullable=False, default="BS")
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fuente: Mapped[str] = mapped_column(String(60), nullable=False, default="BCV")
    metadata_tasa: Mapped[dict | None] = mapped_column("metadata", JSONType, nullable=True)
    activa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
