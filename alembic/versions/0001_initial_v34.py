"""Initial schema V3.4 (8 tables PostgreSQL Mini-SaaS POS Multisede)

Revision ID: 0001_initial_v34
Revises:
Create Date: 2026-12-12
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_v34"
down_revision = None
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "empresas",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("nombre", sa.String(200), nullable=False),
        sa.Column("rif_cedula", sa.String(40), nullable=False, unique=True),
        sa.Column("moneda_base", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("color_primario", sa.String(20), nullable=False, server_default="#047857"),
        sa.Column("logo_url", sa.Text(), nullable=True),
        sa.Column("max_sucursales", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("email_reportes", sa.String(255), nullable=True),
        sa.Column("plan", sa.String(30), nullable=False, server_default="trial"),
        sa.Column("precio_mensual_usd", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("estado_suscripcion", sa.String(30), nullable=False, server_default="trial"),
        sa.Column("fecha_vencimiento", sa.Date(), nullable=False),
        sa.Column("onboarding_completado", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ultimo_recordatorio_enviado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notas_admin", sa.Text(), nullable=True),
        sa.Column("activa", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_empresas_suscripcion_corte", "empresas", ["estado_suscripcion", "fecha_vencimiento"]
    )

    op.create_table(
        "sucursales",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("activa", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("empresa_id", "nombre", name="uq_sucursal_nombre_empresa"),
    )

    op.create_table(
        "usuarios",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=True),
        sa.Column("sucursal_id", sa.Uuid(as_uuid=True), sa.ForeignKey("sucursales.id"), nullable=True),
        sa.Column("nombre", sa.String(150), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("username", sa.String(120), nullable=False, unique=True),
        sa.Column("google_sub", sa.String(255), nullable=True, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("pin_turno_hash", sa.String(255), nullable=True),
        sa.Column("rol", sa.String(30), nullable=False),
        sa.Column("sesion_activa_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("ultimo_dispositivo_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_usuarios_empresa_rol", "usuarios", ["empresa_id", "rol"])

    op.create_table(
        "pagos_suscripcion",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("registrado_por", sa.Uuid(as_uuid=True), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("monto_usd", sa.Numeric(8, 2), nullable=False),
        sa.Column("metodo_pago", sa.String(50), nullable=False),
        sa.Column("referencia", sa.String(120), nullable=True),
        sa.Column("dias_agregados", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("periodo_desde", sa.Date(), nullable=False),
        sa.Column("periodo_hasta", sa.Date(), nullable=False),
        sa.Column("notas", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("monto_usd >= 0", name="ck_pagos_suscripcion_monto_usd"),
    )
    op.create_index("idx_pagos_suscripcion_empresa", "pagos_suscripcion", ["empresa_id", "created_at"])

    op.create_table(
        "tasas_cambio",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("sucursal_id", sa.Uuid(as_uuid=True), sa.ForeignKey("sucursales.id"), nullable=True),
        sa.Column("moneda_origen", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("moneda_destino", sa.String(10), nullable=False, server_default="BS"),
        sa.Column("valor", sa.Numeric(12, 4), nullable=False),
        sa.Column("fuente", sa.String(60), nullable=False, server_default="BCV"),
        sa.Column("metadata", json_type, nullable=True),
        sa.Column("activa", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("valor > 0", name="ck_tasas_cambio_valor_pos"),
    )
    op.create_index("idx_tasa_activa_lookup", "tasas_cambio", ["empresa_id", "sucursal_id", "activa"])

    op.create_table(
        "productos",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("sku", sa.String(80), nullable=False),
        sa.Column("nombre", sa.String(200), nullable=False),
        sa.Column("categoria", sa.String(100), nullable=False),
        sa.Column("tipo_producto", sa.String(30), nullable=False, server_default="unidad"),
        sa.Column("unidad_venta", sa.String(30), nullable=False, server_default="und"),
        sa.Column("moneda_precio", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("referencia_tasa", sa.String(10), nullable=False, server_default="bcv"),
        sa.Column("costo_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("costo_bs", sa.Numeric(14, 2), nullable=True),
        sa.Column("costo_moneda", sa.String(10), nullable=True, server_default="USD"),
        sa.Column("tasa_compra_tipo", sa.String(20), nullable=True),
        sa.Column("tasa_compra_valor", sa.Numeric(12, 4), nullable=True),
        sa.Column("margen_objetivo_pct", sa.Numeric(6, 2), nullable=True),
        sa.Column("historial_costos", json_type, nullable=True),
        sa.Column("precio_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("precio_bs_fijo", sa.Numeric(14, 2), nullable=True),
        sa.Column("imagen_url", sa.Text(), nullable=True),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("precio_usd IS NULL OR precio_usd >= 0", name="ck_productos_precio_usd"),
        sa.UniqueConstraint("empresa_id", "sku", name="uq_producto_sku_empresa"),
    )
    op.create_index("idx_productos_delta_sync", "productos", ["empresa_id", "updated_at"])

    op.create_table(
        "inventario_sucursal",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("sucursal_id", sa.Uuid(as_uuid=True), sa.ForeignKey("sucursales.id"), nullable=False),
        sa.Column("producto_id", sa.Uuid(as_uuid=True), sa.ForeignKey("productos.id"), nullable=False),
        sa.Column("stock_actual", sa.Numeric(12, 3), nullable=False, server_default="0"),
        sa.Column("stock_minimo", sa.Numeric(12, 3), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("sucursal_id", "producto_id", name="uq_stock_sucursal_producto"),
    )
    op.create_index("idx_stock_global_empresa", "inventario_sucursal", ["empresa_id", "producto_id"])

    op.create_table(
        "ventas",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("empresa_id", sa.Uuid(as_uuid=True), sa.ForeignKey("empresas.id"), nullable=False),
        sa.Column("sucursal_id", sa.Uuid(as_uuid=True), sa.ForeignKey("sucursales.id"), nullable=False),
        sa.Column("usuario_id", sa.Uuid(as_uuid=True), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("cajero_nombre_snapshot", sa.String(150), nullable=False),
        sa.Column("cliente_nombre", sa.String(200), nullable=False, server_default="Consumidor Final"),
        sa.Column("cliente_doc", sa.String(60), nullable=False, server_default=""),
        sa.Column("dispositivo_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dispositivo_etiqueta", sa.String(120), nullable=False),
        sa.Column("tasa_cambio_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tasas_cambio.id"), nullable=True),
        sa.Column("fecha", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tasa_aplicada", sa.Numeric(12, 4), nullable=False),
        sa.Column("costo_total_usd", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("total_usd", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_bs", sa.Numeric(14, 2), nullable=False),
        sa.Column("items", json_type, nullable=False),
        sa.Column("pagos", json_type, nullable=False),
        sa.Column("estado", sa.String(30), nullable=False, server_default="completada"),
        sa.Column("sincronizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("anulada_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anulada_por", sa.Uuid(as_uuid=True), sa.ForeignKey("usuarios.id"), nullable=True),
        sa.Column("anulada_por_nombre", sa.String(150), nullable=True),
    )
    op.create_index("idx_ventas_reporte_mensual", "ventas", ["empresa_id", "fecha"])
    op.create_index("idx_ventas_por_sede", "ventas", ["empresa_id", "sucursal_id", "fecha"])
    op.create_index("idx_ventas_auditoria_cajero", "ventas", ["empresa_id", "usuario_id", "fecha"])


def downgrade() -> None:
    op.drop_table("ventas")
    op.drop_table("inventario_sucursal")
    op.drop_table("productos")
    op.drop_table("tasas_cambio")
    op.drop_table("pagos_suscripcion")
    op.drop_table("usuarios")
    op.drop_table("sucursales")
    op.drop_table("empresas")
