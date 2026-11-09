"""What the UI needs to know about this installation before anyone signs in: is it the public demo,
and when does the demo reset. No sign-in, and nothing else (no version, no settings)."""
from fastapi import APIRouter

from app.config import get_settings
from app.models import DEFAULT_TIME_ZONE
from app.schemas import MetaOut

router = APIRouter(prefix="/api/meta", tags=["meta"])


@router.get("", response_model=MetaOut)
def meta() -> MetaOut:
    s = get_settings()
    if not s.is_demo:
        return MetaOut(demo=False)
    return MetaOut(demo=True, demo_reset_time=s.demo_reset_time, demo_time_zone=DEFAULT_TIME_ZONE)
