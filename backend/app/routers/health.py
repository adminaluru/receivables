"""Probes for Docker's HEALTHCHECK and the uptime monitor. No sign-in and no data: problems are named,
never explained (no error text, no revision ids).

  GET /healthz  the process answers (liveness)
  GET /readyz   the database answers on the app's login and its schema is at the latest migration
"""
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.migrations import current_revision, head_revision

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", response_model=None)
def readyz() -> dict[str, str] | JSONResponse:
    try:
        with db.get_engine().connect() as conn:
            current = current_revision(conn)
    except SQLAlchemyError:
        logger.exception("Readiness: the database can't be reached")
        return JSONResponse(status_code=503, content={"status": "not ready", "problem": "database"})
    if current != head_revision():
        logger.warning("Readiness: the database is at migration %s, the code expects %s", current, head_revision())
        return JSONResponse(status_code=503, content={"status": "not ready", "problem": "migrations"})
    return {"status": "ready"}
