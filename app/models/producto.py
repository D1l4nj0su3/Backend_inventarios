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
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, JSONType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Producto(Base):
    __tablename__ = "productos"
    __table_args__ = (
        CheckConstraint("precio_usd IS NULL OR precio_usd >= 0", name="ck_productos_precio_usd"),
        UniqueConstraint("empresa_id", "sku", name="uq_producto_sku_empresa"),
        Index("idx_productos_delta_sync", "empresa_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    empresa_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("empresas.id"), nullable=False
    )
    sku: Mapped[str] = mapped_column(String(80), nullable=False)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    categoria: Mapped[str] = mapped_column(String(100), nullable=False)
    tipo_producto: Mapped[str] = mapped_column(String(30), nullable=False, default="unidad")
    unidad_venta: Mapped[str] = mapped_column(String(30), nullable=False, default="und")
    moneda_precio: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    referencia_tasa: Mapped[str] = mapped_column(String(10), nullable=False, default="bcv")
    costo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    costo_bs: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    costo_moneda: Mapped[str | None] = mapped_column(String(10), nullable=True, default="USD")
    tasa_compra_tipo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tasa_compra_valor: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    margen_objetivo_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    historial_costos: Mapped[list | None] = mapped_column(JSONType, nullable=True, default=list)
    precio_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    precio_bs_fijo: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    imagen_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class InventarioSucursal(Base):
    __tablename__ = "inventario_sucursal"
    __table_args__ = (
        UniqueConstraint("sucursal_id", "producto_id", name="uq_stock_sucursal_producto"),
        Index("idx_stock_global_empresa", "empresa_id", "producto_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    empresa_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("empresas.id"), nullable=False
    )
    sucursal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sucursales.id"), nullable=False
    )
    producto_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("productos.id"), nullable=False
    )
    stock_actual: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    stock_minimo: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
