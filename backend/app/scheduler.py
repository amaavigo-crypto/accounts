import logging
from datetime import date

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app import models_registry  # Ensure all SQLAlchemy models are registered.
from app.database import SessionLocal
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.accounts_receivable.reminder_service import generate_reminder_drafts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("ar_reminder_scheduler")


def run_daily_reminder_generation():
    """Generate reminder drafts for every tenant/company with outstanding invoices."""
    db = SessionLocal()
    try:
        company_scopes = db.query(
            ARInvoice.tenant_id,
            ARInvoice.company_id,
        ).filter(
            ARInvoice.outstanding_amount > 0,
            ARInvoice.status != "CANCELLED",
        ).distinct().all()

        total_created = 0
        for tenant_id, company_id in company_scopes:
            try:
                created = generate_reminder_drafts(
                    db=db,
                    tenant_id=tenant_id,
                    company_id=company_id,
                    target_date=date.today(),
                )
                total_created += len(created)
                logger.info(
                    "Tenant %s / company %s: created %s reminder drafts",
                    tenant_id, company_id, len(created),
                )
            except Exception:
                db.rollback()
                logger.exception(
                    "Reminder generation failed for tenant %s / company %s",
                    tenant_id, company_id,
                )

        logger.info("Daily reminder run completed. Total drafts created: %s", total_created)
    finally:
        db.close()


def _run_recurring_billing(db):
    """Creates DRAFT invoices for recurring plans that are due. Each company is isolated: one failure does not stop the rest."""
    from datetime import date
    from app.core.deps import Scope
    from app.modules.revenue_ops.models import RecurringPlan
    from app.modules.revenue_ops.routes import run_due_for_company
    pairs = db.query(RecurringPlan.tenant_id, RecurringPlan.company_id).filter(RecurringPlan.status == "ACTIVE").distinct().all()
    for tenant_id, company_id in pairs:
        try:
            made = run_due_for_company(db, Scope(tenant_id=tenant_id, company_id=company_id, user=None, roles={"ADMIN"}), date.today())
            db.commit()
            logger.info("Recurring billing company %s: %s results", company_id, len(made))
        except Exception:
            db.rollback()
            logger.exception("Recurring billing failed for company %s", company_id)


def run_daily_finance_jobs():
    """Compliance task generation + reminders, and Tally stale-claim sweep."""
    from app.modules.compliance.models import ComplianceObligation
    from app.modules.compliance.routes import generate_tasks, run_reminders
    from app.modules.integrations.tally.services import sweep_stale_claims

    db = SessionLocal()
    try:
        scopes = db.query(ComplianceObligation.tenant_id, ComplianceObligation.company_id).filter(
            ComplianceObligation.applicable.is_(True)).distinct().all()
        created = sum(generate_tasks(db, t, c) for t, c in scopes)
        reminders = run_reminders(db)
        swept = sweep_stale_claims(db)
        db.commit()
        _run_recurring_billing(db)
        logger.info("Compliance tasks created %s, reminders %s, stale Tally claims %s", created, reminders, swept)
    except Exception:
        db.rollback()
        logger.exception("Daily finance jobs failed")
    finally:
        db.close()


def main():
    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(
        run_daily_reminder_generation,
        trigger=CronTrigger(hour=9, minute=0, timezone="Asia/Kolkata"),
        id="daily_ar_reminder_generation",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_daily_finance_jobs,
        trigger=CronTrigger(hour=8, minute=30, timezone="Asia/Kolkata"),
        id="daily_finance_jobs",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    logger.info("AR reminder scheduler started. It will run daily at 09:00 Asia/Kolkata.")
    scheduler.start()


if __name__ == "__main__":
    main()
