"""APScheduler tabanlı zamanlayıcı servisi.

Jobs:
- expire_decisions: 24 saat, vadesi geçmiş OPEN kararları EXPIRED yap
- refresh_macro: 24 saat, EVDS/FRED/yfinance makro verilerini çekip macro_data'ya yaz
- auto_retrospective (opsiyonel): AUTO_RETROSPECTIVE=true iken EXPIRED kararlar için AI retrospektif
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler

logger = logging.getLogger("futurewallet")

_scheduler: Optional[BackgroundScheduler] = None


def _run_expire_decisions() -> None:
    """Vadesi geçmiş kararları EXPIRED yapma job'u (hatalar loglanır, scheduler'ı düşürmez)."""
    from services.decision_service import auto_close_expired_decisions

    try:
        closed = auto_close_expired_decisions()
        logger.info("expire_decisions job: %d karar EXPIRED yapıldı", len(closed))
    except Exception as exc:
        logger.error("expire_decisions job başarısız: %s", exc)


def _run_daily_macro_refresh() -> None:
    """Günlük macro_data yenileme job gövdesi (hatalar loglanır, scheduler'ı düşürmez)."""
    from services.benchmark_service import fetch_and_save_macro_data

    try:
        fetch_and_save_macro_data()
    except Exception as exc:
        logger.error("Günlük makro veri çekimi başarısız: %s", exc)


def _run_auto_retrospective() -> None:
    """AUTO_RETROSPECTIVE=true iken EXPIRED kararlar için AI retrospektif üretir."""
    try:
        from services.ai_service import generate_retrospective_for_expired_decisions
        from services.pb import get_admin_client

        admin = get_admin_client()
        count = generate_retrospective_for_expired_decisions(admin)
        logger.info("auto_retrospective job: %d karar için retrospektif üretildi", count)
    except Exception as exc:
        logger.error("auto_retrospective job başarısız: %s", exc)


def start_scheduler() -> None:
    """APScheduler'ı başlat ve job'ları ekle."""
    global _scheduler

    from config import AUTO_RETROSPECTIVE, ENABLE_SCHEDULER, SCHEDULER_LEADER, WEB_CONCURRENCY

    if not ENABLE_SCHEDULER:
        logger.info("ENABLE_SCHEDULER=false; scheduler başlatılmıyor")
        return

    # Çok worker koruması: yalnızca tek worker veya SCHEDULER_LEADER=true olan süreçte başlat
    if WEB_CONCURRENCY > 1 and not SCHEDULER_LEADER:
        logger.warning(
            "WEB_CONCURRENCY=%d (>1) ve SCHEDULER_LEADER değil; APScheduler başlatılmıyor. "
            "Sadece bir süreçte SCHEDULER_LEADER=true ile çalıştırın.",
            WEB_CONCURRENCY,
        )
        return

    _scheduler = BackgroundScheduler()
    first_run = datetime.now(timezone.utc) + timedelta(seconds=30)

    _scheduler.add_job(
        _run_expire_decisions,
        "interval",
        hours=24,
        id="expire_decisions",
        replace_existing=True,
        next_run_time=first_run,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=300,
    )

    _scheduler.add_job(
        _run_daily_macro_refresh,
        "interval",
        hours=24,
        id="refresh_macro",
        replace_existing=True,
        next_run_time=first_run,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=300,
    )

    if AUTO_RETROSPECTIVE:
        _scheduler.add_job(
            _run_auto_retrospective,
            "interval",
            hours=24,
            id="auto_retrospective",
            replace_existing=True,
            next_run_time=first_run,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        logger.info("auto_retrospective job eklendi (AUTO_RETROSPECTIVE=true)")

    _scheduler.start()
    logger.info("APScheduler başlatıldı (ilk çalışma ~30 sn sonra).")


def shutdown_scheduler() -> None:
    """Scheduler'ı kapat."""
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("APScheduler durduruldu.")


def get_scheduler() -> Optional[BackgroundScheduler]:
    """Mevcut scheduler instance'ını döner (testler için)."""
    return _scheduler
