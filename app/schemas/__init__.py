from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


# --- Auth & Onboarding ---


class RegistroRequest(BaseModel):
    nombre_dueno: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    nombre_empresa: str = Field(min_length=2, max_length=200)
    dispositivo_id: UUID | None = None


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    dispositivo_id: UUID | None = None


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(min_length=10)
    dispositivo_id: UUID | None = None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class SedeOnboardingInput(BaseModel):
    id: UUID | None = None
    nombre: str = Field(min_length=2, max_length=120)


class CajeroOnboardingInput(BaseModel):
    nombre: str = Field(min_length=2, max_length=150)
    email: EmailStr | None = None
    pin: str = Field(min_length=4, max_length=12)
    sucursal_nombre: str | None = None


class OnboardingCompletarRequest(BaseModel):
    nombre: str = Field(min_length=2, max_length=200)
    rif_cedula: str = Field(min_length=3, max_length=40)
    email_reportes: EmailStr | None = None
    color_primario: str = Field(default="#047857", pattern=r"^#[0-9a-fA-F]{6}$")
    logo_url: str | None = None
    sedes: list[SedeOnboardingInput] = Field(min_length=1)
    pin_admin: str = Field(min_length=4, max_length=12)
    cajeros: list[CajeroOnboardingInput] = Field(default_factory=list)


# --- Superadmin ---


class EmpresaSuperadminPatch(BaseModel):
    activa: bool | None = None
    estado_suscripcion: Literal["trial", "activa", "por_vencer", "vencida", "suspendida"] | None = None
    plan: Literal["trial", "basico", "multisede"] | None = None
    precio_mensual_usd: Decimal | None = Field(default=None, ge=0)
    max_sucursales: int | None = Field(default=None, ge=1, le=20)
    fecha_vencimiento: date | None = None
    notas_admin: str | None = None


class PagoSuscripcionCreate(BaseModel):
    monto_usd: Decimal = Field(ge=0)
    metodo_pago: str = Field(default="Pago Movil", max_length=50)
    referencia: str | None = Field(default="", max_length=120)
    dias_agregados: int = Field(default=30, ge=1, le=365)
    notas: str | None = Field(default="", max_length=500)


# --- Tasas ---


class TasasPutRequest(BaseModel):
    bcv: Decimal | None = Field(default=None, gt=0)
    bcv_fuente: str = Field(default="BCV (Manual)", max_length=60)
    bcv_metadata: dict[str, Any] | None = None
    paralela: Decimal | None = Field(default=None, gt=0)
    paralela_fuente: str = Field(default="USDT (Manual)", max_length=60)
    paralela_metadata: dict[str, Any] | None = None


# --- Productos & Inventario ---


class StockSedeInput(BaseModel):
    stock: Decimal = Field(default=Decimal("0"), ge=0)
    stock_minimo: Decimal = Field(default=Decimal("0"), ge=0)


class ProductoUpsertRequest(BaseModel):
    id: UUID | None = None
    sku: str = Field(min_length=1, max_length=80)
    nombre: str = Field(min_length=1, max_length=200)
    categoria: str = Field(default="General", max_length=100)
    tipo_producto: Literal["unidad", "paquete", "granel", "servicio"] = "unidad"
    unidad_venta: str = Field(default="und", max_length=30)
    moneda_precio: Literal["USD", "BS"] = "USD"
    referencia_tasa: Literal["bcv", "ref"] = "bcv"
    costo_usd: Decimal | None = Field(default=None, ge=0)
    costo_bs: Decimal | None = Field(default=None, ge=0)
    costo_moneda: Literal["USD", "BS"] = "USD"
    tasa_compra_tipo: Literal["bcv", "ref", "manual"] | None = "bcv"
    tasa_compra_valor: Decimal | None = Field(default=None, ge=0)
    margen_objetivo_pct: Decimal | None = Field(default=None, ge=0)
    precio_usd: Decimal | None = Field(default=None, ge=0)
    precio_bs_fijo: Decimal | None = Field(default=None, ge=0)
    imagen_url: str | None = None
    activo: bool = True
    inventario: dict[str, StockSedeInput] = Field(default_factory=dict)


class ReponerStockRequest(BaseModel):
    sucursal_id: UUID
    delta: Decimal
    moneda_factura: Literal["USD", "BS"] | None = None
    costo_ingresado: Decimal | None = Field(default=None, gt=0)
    tasa_compra_tipo: Literal["bcv", "ref", "manual"] = "bcv"
    tasa_compra_valor: Decimal | None = Field(default=None, gt=0)
    actualizar_costo: bool = True
    recalcular_precio: bool = False


# --- Usuarios & Empresa ---


class UsuarioCreateRequest(BaseModel):
    nombre: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str | None = Field(default=None, min_length=6, max_length=128)
    pin_turno: str = Field(min_length=4, max_length=12)
    rol: Literal["admin", "cajero"] = "cajero"
    sucursal_id: UUID | None = None


class UsuarioPatchRequest(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=150)
    pin_turno: str | None = Field(default=None, min_length=4, max_length=12)
    sucursal_id: UUID | None = None
    activo: bool | None = None


class EmpresaConfigPatch(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=200)
    color_primario: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo_url: str | None = None
    email_reportes: EmailStr | None = None
    sedes: list[SedeOnboardingInput] | None = None


# --- Sync Ventas ---


class VentaSyncItem(BaseModel):
    id: UUID
    sucursal_id: UUID
    usuario_id: UUID | None = None
    cajero_nombre_snapshot: str = "Sin usuario"
    cliente_nombre: str = "Consumidor Final"
    cliente_doc: str = ""
    dispositivo_id: UUID | None = None
    dispositivo_etiqueta: str = "Caja local"
    tasa_cambio_id: UUID | None = None
    fecha: datetime
    tasa_aplicada: Decimal = Field(gt=0)
    costo_total_usd: Decimal = Field(default=Decimal("0"), ge=0)
    total_usd: Decimal = Field(ge=0)
    total_bs: Decimal = Field(ge=0)
    items: list[dict[str, Any]] = Field(min_length=1)
    pagos: list[dict[str, Any]] = Field(min_length=1)
    estado: Literal["completada", "anulada"] = "completada"
    anulada_en: datetime | None = None
    anulada_por: UUID | None = None
    anulada_por_nombre: str | None = None


class SyncVentasRequest(BaseModel):
    ventas: list[VentaSyncItem] = Field(default_factory=list)
