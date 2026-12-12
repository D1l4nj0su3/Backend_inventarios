import re
import statistics
import time
from datetime import datetime, timezone
from decimal import Decimal

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tasa import TasaCambio

CACHE_TTL_SEGUNDOS = 15 * 60
_cache: dict = {"expira": 0.0, "datos": None}


def _redondear(valor: float, decimales: int = 2) -> float:
    return round(float(valor), decimales)


async def _obtener_bcv(client: httpx.AsyncClient) -> dict | None:
    try:
        res = await client.get("https://ve.dolarapi.com/v1/dolares/oficial")
        if res.status_code == 200:
            data = res.json()
            prom = float(data.get("promedio") or 0)
            if prom > 0:
                return {
                    "valor": _redondear(prom),
                    "valor_exacto": prom,
                    "fuente": "BCV",
                    "origen": "ve.dolarapi.com",
                    "fecha_referencia": data.get("fechaActualizacion"),
                }
    except Exception:
        pass

    try:
        res = await client.get("https://www.bcv.org.ve/", follow_redirects=True)
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, "html.parser")
            nodo = soup.select_one("#dolar strong")
            if nodo:
                bruto = re.sub(r"[^0-9,.]", "", nodo.get_text(strip=True)).replace(",", ".")
                val = float(bruto)
                if val > 0:
                    return {
                        "valor": _redondear(val),
                        "valor_exacto": val,
                        "fuente": "BCV",
                        "origen": "bcv.org.ve",
                        "fecha_referencia": datetime.now(timezone.utc).isoformat(),
                    }
    except Exception:
        pass

    try:
        res = await client.get("https://open.er-api.com/v6/latest/USD")
        if res.status_code == 200:
            ves = float((res.json().get("rates") or {}).get("VES") or 0)
            if ves > 0:
                return {
                    "valor": _redondear(ves),
                    "valor_exacto": ves,
                    "fuente": "BCV (Respaldo)",
                    "origen": "open.er-api.com",
                    "fecha_referencia": datetime.now(timezone.utc).isoformat(),
                }
    except Exception:
        pass

    return None


async def _obtener_usdt_binance(client: httpx.AsyncClient) -> dict | None:
    try:
        res = await client.post(
            "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search",
            json={
                "asset": "USDT",
                "fiat": "VES",
                "tradeType": "BUY",
                "page": 1,
                "rows": 10,
                "publisherType": "merchant",
                "payTypes": [],
            },
        )
        if res.status_code == 200:
            anuncios = res.json().get("data") or []
            precios = [
                float(item["adv"]["price"])
                for item in anuncios
                if item.get("adv", {}).get("price")
            ]
            if precios:
                mediana = statistics.median(precios)
                return {
                    "valor": _redondear(mediana),
                    "valor_exacto": mediana,
                    "fuente": "USDT (Binance P2P)",
                    "origen": "p2p.binance.com",
                    "muestras": len(precios),
                }
    except Exception:
        pass

    try:
        res = await client.get("https://ve.dolarapi.com/v1/dolares/paralelo")
        if res.status_code == 200:
            data = res.json()
            prom = float(data.get("promedio") or 0)
            if prom > 0:
                return {
                    "valor": _redondear(prom),
                    "valor_exacto": prom,
                    "fuente": "USDT (DolarAPI)",
                    "origen": "ve.dolarapi.com",
                    "muestras": 1,
                }
    except Exception:
        pass

    return None


async def obtener_tasas_externas(forzar: bool = False) -> dict:
    ahora = time.time()
    if not forzar and _cache["datos"] and ahora < _cache["expira"]:
        return {**_cache["datos"], "desde_cache": True}

    async with httpx.AsyncClient(timeout=8.0, verify=False) as client:
        bcv = await _obtener_bcv(client)
        usdt = await _obtener_usdt_binance(client)

    payload = {
        "ok": bool(bcv or usdt),
        "bcv": bcv,
        "usdt": usdt,
        "consultado_en": datetime.now(timezone.utc).isoformat(),
        "desde_cache": False,
    }
    if payload["ok"]:
        _cache["datos"] = payload
        _cache["expira"] = ahora + CACHE_TTL_SEGUNDOS
    return payload


async def obtener_tasas_activas_empresa(db: AsyncSession, empresa_id) -> dict:
    result = await db.execute(
        select(TasaCambio)
        .where(TasaCambio.empresa_id == empresa_id, TasaCambio.activa.is_(True))
        .order_by(TasaCambio.created_at.desc())
    )
    tasas = list(result.scalars().all())
    global_tasa = None
    paralela_tasa = None

    for t in tasas:
        es_paralela = "usdt" in t.fuente.lower() or "ref" in t.fuente.lower() or "paralel" in t.fuente.lower()
        entrada = {
            "id": str(t.id),
            "valor": float(t.valor),
            "fuente": t.fuente,
            "metadata": t.metadata_tasa or {},
            "actualizada_en": t.created_at.isoformat(),
        }
        if es_paralela and paralela_tasa is None:
            paralela_tasa = entrada
        elif not es_paralela and global_tasa is None:
            global_tasa = entrada

    ahora = datetime.now(timezone.utc).isoformat()
    return {
        "global": global_tasa or {"valor": 55.0, "fuente": "BCV", "actualizada_en": ahora},
        "paralela": paralela_tasa or {"valor": 62.0, "fuente": "USDT (Manual)", "actualizada_en": ahora},
    }


async def guardar_tasa_empresa(
    db: AsyncSession,
    empresa_id,
    valor: Decimal,
    fuente: str,
    es_paralela: bool,
    metadata: dict | None = None,
) -> TasaCambio:
    result = await db.execute(
        select(TasaCambio).where(TasaCambio.empresa_id == empresa_id, TasaCambio.activa.is_(True))
    )
    for t in result.scalars().all():
        t_paralela = "usdt" in t.fuente.lower() or "ref" in t.fuente.lower() or "paralel" in t.fuente.lower()
        if t_paralela == es_paralela:
            t.activa = False

    nueva = TasaCambio(
        empresa_id=empresa_id,
        sucursal_id=None,
        moneda_origen="USD",
        moneda_destino="BS",
        valor=valor,
        fuente=fuente,
        metadata_tasa=metadata,
        activa=True,
    )
    db.add(nueva)
    await db.flush()
    return nueva
