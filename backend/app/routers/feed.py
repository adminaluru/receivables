"""The logged-in user's notifications feed (role=user)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import FeedItem
from app.security import require_user
from app.services import feed

router = APIRouter(prefix="/api/feed", tags=["feed"])


@router.get("", response_model=list[FeedItem])
def my_feed(user: User = Depends(require_user), db: Session = Depends(get_db)) -> list[FeedItem]:
    """Everything the user has sent or started, with its status and whose move it is. Newest first."""
    return feed.my_feed(db, user)
