import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, JSONType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Venta(Base):
    __tablename__ = "ventas"
    __table_args__ = (
        Index("idx_ventas_reporte_mensual", "empresa_id", "fecha"),
        Index("idx_ventas_por_sede", "empresa_id", "sucursal_id", "fecha"),
        Index("idx_ventas_auditoria_cajero", "empresa_id", "usuario_id", "fecha"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    empresa_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("empresas.id"), nullable=False
    )
    sucursal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sucursales.id"), nullable=False
    )
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("usuarios.id"), nullable=False
    )
    cajero_nombre_snapshot: Mapped[str] = mapped_column(String(150), nullable=False)
    cliente_nombre: Mapped[str] = mapped_column(String(200), nullable=False, default="Consumidor Final")
    cliente_doc: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    dispositivo_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dispositivo_etiqueta: Mapped[str] = mapped_column(String(120), nullable=False)
    tasa_cambio_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tasas_cambio.id"), nullable=True
    )
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tasa_aplicada: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    costo_total_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_bs: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    items: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    pagos: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    estado: Mapped[str] = mapped_column(String(30), nullable=False, default="completada")
    sincronizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    anulada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anulada_por: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("usuarios.id"), nullable=True
    )
    anulada_por_nombre: Mapped[str | None] = mapped_column(String(150), nullable=True)
