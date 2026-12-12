from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import SessionLocal
from app.routers import auth, onboarding, productos, reportes, superadmin, sync, tasas, usuarios
from app.services.billing_job import ejecutar_recordatorios_diarios


async def _job_recordatorios() -> None:
    async with SessionLocal() as db:
        await ejecutar_recordatorios_diarios(db)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    scheduler = None
    if settings.ENABLE_SCHEDULER:
        try:
            tz = ZoneInfo(settings.TIMEZONE)
        except Exception:
            tz = None
        scheduler = AsyncIOScheduler(timezone=tz)
        scheduler.add_job(
            _job_recordatorios,
            CronTrigger(hour=8, minute=0, timezone=tz),
            id="billing_reminders_daily",
            replace_existing=True,
        )
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


settings = get_settings()
app = FastAPI(
    title="POS Multisede Mini-SaaS API",
    version="3.4.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(onboarding.router)
app.include_router(superadmin.router)
app.include_router(superadmin.cron_router)
app.include_router(sync.router)
app.include_router(tasas.router)
app.include_router(productos.router)
app.include_router(usuarios.router)
app.include_router(reportes.router)


@app.get("/health")
async def health():
    return {"ok": True, "version": "3.4.0"}
