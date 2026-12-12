import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Empresa(Base):
    __tablename__ = "empresas"
    __table_args__ = (
        Index("idx_empresas_suscripcion_corte", "estado_suscripcion", "fecha_vencimiento"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    rif_cedula: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    moneda_base: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    color_primario: Mapped[str] = mapped_column(String(20), nullable=False, default="#047857")
    logo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_sucursales: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    email_reportes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    plan: Mapped[str] = mapped_column(String(30), nullable=False, default="trial")
    precio_mensual_usd: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("0.00"))
    estado_suscripcion: Mapped[str] = mapped_column(String(30), nullable=False, default="trial")
    fecha_vencimiento: Mapped[date] = mapped_column(Date, nullable=False)
    onboarding_completado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ultimo_recordatorio_enviado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notas_admin: Mapped[str | None] = mapped_column(Text, nullable=True)
    activa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    sucursales = relationship("Sucursal", back_populates="empresa", cascade="all, delete-orphan")
    pagos = relationship("PagoSuscripcion", back_populates="empresa", cascade="all, delete-orphan")


class PagoSuscripcion(Base):
    __tablename__ = "pagos_suscripcion"
    __table_args__ = (
        CheckConstraint("monto_usd >= 0", name="ck_pagos_suscripcion_monto_usd"),
        Index("idx_pagos_suscripcion_empresa", "empresa_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    empresa_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("empresas.id"), nullable=False
    )
    registrado_por: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("usuarios.id"), nullable=False
    )
    monto_usd: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    metodo_pago: Mapped[str] = mapped_column(String(50), nullable=False)
    referencia: Mapped[str | None] = mapped_column(String(120), nullable=True)
    dias_agregados: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    periodo_desde: Mapped[date] = mapped_column(Date, nullable=False)
    periodo_hasta: Mapped[date] = mapped_column(Date, nullable=False)
    notas: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    empresa = relationship("Empresa", back_populates="pagos")
