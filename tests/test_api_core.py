import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool

from app.core.security import create_token_pair
from app.database import build_async_engine_config
from app.models.empresa import Empresa
from app.models.usuario import Usuario
from app.services.billing_job import ejecutar_recordatorios_diarios


async def _registrar_y_onboard(client: AsyncClient, email: str, empresa_nombre: str, rif: str) -> dict:
    reg = await client.post(
        "/api/v1/auth/registro",
        json={
            "nombre_dueno": "Dueno Prueba",
            "email": email,
            "password": "password123",
            "nombre_empresa": empresa_nombre,
        },
    )
    assert reg.status_code == 201, reg.text
    data = reg.json()
    assert data["empresa"]["estado_suscripcion"] == "trial"
    assert data["empresa"]["onboarding_completado"] is False
    assert "password_hash" not in data["usuario"]

    headers = {"Authorization": f"Bearer {data['access_token']}"}
    onb = await client.post(
        "/api/v1/onboarding/completar",
        headers=headers,
        json={
            "nombre": empresa_nombre,
            "rif_cedula": rif,
            "email_reportes": email,
            "color_primario": "#047857",
            "sedes": [{"nombre": "Sede Centro"}, {"nombre": "Sede Norte"}],
            "pin_admin": "0000",
            "cajeros": [
                {
                    "nombre": "Ana Cajera",
                    "email": f"cajero.{rif.lower()}@test.com",
                    "pin": "1111",
                    "sucursal_nombre": "Sede Centro",
                }
            ],
        },
    )
    assert onb.status_code == 200, onb.text
    onb_data = onb.json()
    assert onb_data["empresa"]["onboarding_completado"] is True
    assert len(onb_data["empresa"]["sucursales"]) == 2
    return {
        "headers": headers,
        "refresh_token": data["refresh_token"],
        "empresa": onb_data["empresa"],
        "usuario": onb_data["usuario"],
    }


@pytest.mark.asyncio
async def test_aislamiento_multitenant_y_sanitizacion_cajero(
    client: AsyncClient, db_session: AsyncSession
):
    tenant_a = await _registrar_y_onboard(client, "a@comercio.com", "Mascotas A", "J-11111111-1")
    tenant_b = await _registrar_y_onboard(client, "b@comercio.com", "Mascotas B", "J-22222222-2")

    sede_a1 = tenant_a["empresa"]["sucursales"][0]["id"]
    prod_res = await client.post(
        "/api/v1/productos",
        headers=tenant_a["headers"],
        json={
            "sku": "ALI-01",
            "nombre": "Alimento Premium",
            "categoria": "Alimentos",
            "tipo_producto": "granel",
            "unidad_venta": "kg",
            "moneda_precio": "USD",
            "referencia_tasa": "ref",
            "costo_usd": 3.50,
            "costo_bs": 217.00,
            "tasa_compra_tipo": "ref",
            "tasa_compra_valor": 62.0,
            "margen_objetivo_pct": 40,
            "precio_usd": 4.90,
            "inventario": {sede_a1: {"stock": 20, "stock_minimo": 5}},
        },
    )
    assert prod_res.status_code == 201, prod_res.text
    producto = prod_res.json()["producto"]
    assert producto["costo_usd"] == 3.5

    # Tenant B no debe ver productos de Tenant A.
    prods_b = await client.get("/api/v1/productos", headers=tenant_b["headers"])
    assert prods_b.status_code == 200
    assert prods_b.json()["productos"] == []

    # Activa sesion del cajero de Tenant A para verificar sanitizacion estricta.
    cajero = (
        await db_session.execute(
            select(Usuario).where(
                Usuario.empresa_id == uuid.UUID(tenant_a["empresa"]["id"]),
                Usuario.rol == "cajero",
            )
        )
    ).scalar_one()
    cajero.sesion_activa_id = uuid.uuid4()
    await db_session.commit()
    cajero_headers = {"Authorization": f"Bearer {create_token_pair(cajero)['access_token']}"}

    boot = await client.get("/api/v1/sync/bootstrap", headers=cajero_headers)
    assert boot.status_code == 200
    cat_cajero = boot.json()["catalogo_local"]
    assert len(cat_cajero) == 1
    for campo_privado in (
        "costo_usd",
        "costo_bs",
        "costo_moneda",
        "tasa_compra_tipo",
        "tasa_compra_valor",
        "margen_objetivo_pct",
        "historial_costos",
    ):
        assert campo_privado not in cat_cajero[0]

    # Cajero no puede crear productos ni cambiar tasas.
    forbidden = await client.put("/api/v1/tasas", headers=cajero_headers, json={"bcv": 60})
    assert forbidden.status_code == 403

    # Reporte mensual para cajero no incluye columnas de costo.
    csv_cajero = await client.get("/api/v1/reportes/mensual", headers=cajero_headers)
    assert csv_cajero.status_code == 200
    assert "Costo Total USD" not in csv_cajero.text


@pytest.mark.asyncio
async def test_sync_ventas_idempotente_y_anulacion(client: AsyncClient):
    tenant = await _registrar_y_onboard(client, "sync@comercio.com", "Tienda Sync", "J-33333333-3")
    sede_id = tenant["empresa"]["sucursales"][0]["id"]

    prod = (
        await client.post(
            "/api/v1/productos",
            headers=tenant["headers"],
            json={
                "sku": "ARENA-01",
                "nombre": "Arena Sanitaria",
                "categoria": "Higiene",
                "tipo_producto": "paquete",
                "unidad_venta": "paquete",
                "moneda_precio": "USD",
                "precio_usd": 7.80,
                "costo_usd": 5.00,
                "inventario": {sede_id: {"stock": 10, "stock_minimo": 2}},
            },
        )
    ).json()["producto"]

    venta_id = str(uuid.uuid4())
    venta_payload = {
        "id": venta_id,
        "sucursal_id": sede_id,
        "cajero_nombre_snapshot": "Dueno Prueba",
        "cliente_nombre": "Consumidor Final",
        "cliente_doc": "",
        "dispositivo_id": str(uuid.uuid4()),
        "dispositivo_etiqueta": "Caja 1",
        "fecha": datetime.now(timezone.utc).isoformat(),
        "tasa_aplicada": 55.0,
        "costo_total_usd": 10.0,
        "total_usd": 15.60,
        "total_bs": 858.0,
        "items": [
            {
                "producto_id": prod["id"],
                "sku": "ARENA-01",
                "nombre_snapshot": "Arena Sanitaria",
                "tipo_producto": "paquete",
                "unidad_venta": "paquete",
                "cantidad": 2,
                "costo_unit_usd_snapshot": 5.0,
                "precio_unit_usd": 7.80,
                "precio_unit_bs": 429.0,
                "subtotal_usd": 15.60,
                "subtotal_bs": 858.0,
            }
        ],
        "pagos": [{"metodo": "Efectivo Bs", "moneda": "BS", "monto": 858.0, "referencia": ""}],
        "estado": "completada",
    }

    # 1er envio: acepta y descuenta 2 unidades (10 -> 8).
    res1 = await client.post("/api/v1/sync/ventas", headers=tenant["headers"], json={"ventas": [venta_payload]})
    assert res1.status_code == 200
    assert res1.json()["aceptadas"] == [venta_id]

    # 2do envio identico: marca duplicada sin descontar de nuevo.
    res2 = await client.post("/api/v1/sync/ventas", headers=tenant["headers"], json={"ventas": [venta_payload]})
    assert res2.json()["duplicadas"] == [venta_id]

    prods = (await client.get("/api/v1/productos", headers=tenant["headers"])).json()["productos"]
    assert prods[0]["inventario"][sede_id]["stock"] == 8.0

    # 3er envio con estado anulada: devuelve stock (8 -> 10).
    anulada_payload = {**venta_payload, "estado": "anulada", "anulada_en": datetime.now(timezone.utc).isoformat()}
    res3 = await client.post("/api/v1/sync/ventas", headers=tenant["headers"], json={"ventas": [anulada_payload]})
    assert res3.json()["aceptadas"] == [venta_id]

    prods_after = (await client.get("/api/v1/productos", headers=tenant["headers"])).json()["productos"]
    assert prods_after[0]["inventario"][sede_id]["stock"] == 10.0


@pytest.mark.asyncio
async def test_superadmin_suspension_pagos_y_recordatorios(
    client: AsyncClient, db_session: AsyncSession
):
    tenant = await _registrar_y_onboard(client, "pago@comercio.com", "Comercio Pago", "J-44444444-4")
    emp_id = tenant["empresa"]["id"]

    # Superadmin no entra por /auth/login publico.
    bad_login = await client.post(
        "/api/v1/auth/login", json={"email": "super@pos.com", "password": "super1234"}
    )
    assert bad_login.status_code == 401

    # Superadmin entra por puerta privada /admin/auth/login.
    sa_login = await client.post(
        "/api/v1/admin/auth/login", json={"email": "super@pos.com", "password": "super1234"}
    )
    assert sa_login.status_code == 200
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    # Suspender en 1 clic -> comercio bloqueado con 403 SUSCRIPCION_SUSPENDIDA.
    susp = await client.patch(
        f"/api/v1/superadmin/empresas/{emp_id}", headers=sa_headers, json={"activa": False}
    )
    assert susp.status_code == 200
    assert susp.json()["empresa"]["estado_suscripcion"] == "suspendida"

    blocked_sync = await client.get("/api/v1/sync/bootstrap", headers=tenant["headers"])
    assert blocked_sync.status_code == 403
    assert blocked_sync.json()["detail"]["code"] == "SUSCRIPCION_SUSPENDIDA"

    # Registrar pago +30d -> reactiva y extiende vencimiento.
    pago = await client.post(
        f"/api/v1/superadmin/empresas/{emp_id}/pagos",
        headers=sa_headers,
        json={"monto_usd": 20, "metodo_pago": "Pago Movil", "referencia": "PM-999", "dias_agregados": 30},
    )
    assert pago.status_code == 201
    assert pago.json()["empresa"]["activa"] is True
    assert pago.json()["empresa"]["estado_suscripcion"] == "activa"

    # Job diario de recordatorios: simula fecha vencida ayer sin suspender automaticamente.
    emp = (await db_session.execute(select(Empresa).where(Empresa.id == uuid.UUID(emp_id)))).scalar_one()
    hoy = date.today()
    emp.fecha_vencimiento = hoy - timedelta(days=1)
    await db_session.commit()

    r1 = await ejecutar_recordatorios_diarios(db_session, hoy=hoy)
    assert r1["vencidas"] == 1
    assert r1["correo_enviado"] is True
    await db_session.refresh(emp)
    assert emp.estado_suscripcion == "vencida"
    assert emp.activa is True  # Nunca corta la caja automaticamente.

    # Segunda corrida el mismo dia: idempotente, no reenvia correo.
    r2 = await ejecutar_recordatorios_diarios(db_session, hoy=hoy)
    assert r2["total_alertas"] == 0
    assert r2["correo_enviado"] is False


@pytest.mark.asyncio
async def test_sesion_reemplazada_al_iniciar_en_otro_equipo(client: AsyncClient):
    tenant = await _registrar_y_onboard(client, "single@comercio.com", "Single Session", "J-55555555-5")
    token_viejo = tenant["headers"]

    login2 = await client.post(
        "/api/v1/auth/login",
        json={"email": "single@comercio.com", "password": "password123"},
    )
    assert login2.status_code == 200

    res_viejo = await client.get("/api/v1/auth/me", headers=token_viejo)
    assert res_viejo.status_code == 401
    assert res_viejo.json()["detail"]["code"] == "SESION_REEMPLAZADA"


def test_normalizacion_url_supabase_pooler():
    url, kwargs = build_async_engine_config(
        "postgresql://postgres.abc:secret@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require&pgbouncer=true"
    )
    assert url.startswith("postgresql+asyncpg://")
    assert "sslmode" not in url
    assert "pgbouncer" not in url
    assert kwargs["poolclass"] is NullPool
    assert kwargs["connect_args"]["ssl"] == "require"
    assert kwargs["connect_args"]["statement_cache_size"] == 0
    assert kwargs["connect_args"]["prepared_statement_cache_size"] == 0


@pytest.mark.asyncio
async def test_logo_dataurl_sin_disco_y_cron_externo(client: AsyncClient):
    tenant = await _registrar_y_onboard(client, "img@comercio.com", "Comercio Img", "J-66666666-6")

    buf = io.BytesIO()
    Image.new("RGB", (600, 300), color=(4, 120, 87)).save(buf, format="PNG")
    res_logo = await client.post(
        "/api/v1/onboarding/logo",
        headers=tenant["headers"],
        files={"archivo": ("logo.png", buf.getvalue(), "image/png")},
    )
    assert res_logo.status_code == 200, res_logo.text
    assert res_logo.json()["logo_url"].startswith("data:image/webp;base64,")

    # Cron externo requiere X-Cron-Secret valido.
    sin_secret = await client.post("/api/v1/cron/recordatorios")
    assert sin_secret.status_code == 403

    con_secret = await client.post(
        "/api/v1/cron/recordatorios", headers={"X-Cron-Secret": "cron-test-secret-123"}
    )
    assert con_secret.status_code == 200
    assert "total_alertas" in con_secret.json()
