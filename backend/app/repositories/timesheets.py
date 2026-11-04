"""Data access for timesheets: time entries, submissions and their screenshots.
The only module that queries the time_entries / timesheet_* tables."""
from datetime import date

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    Assignment, EntryType, TimeEntry, TimesheetAttachment, TimesheetStatus, TimesheetSubmission, User,
)


class TimesheetRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- time entries (several a day: one per assignment and type)
    def get_entry(self, entry_id: int) -> TimeEntry | None:
        return self.db.get(TimeEntry, entry_id)

    def list_for_week(self, user_id: int, week_start: date) -> list[TimeEntry]:
        """The week's entries in date order; a day's entries in the order they were saved."""
        return list(self.db.scalars(
            select(TimeEntry)
            .where(TimeEntry.user_id == user_id, TimeEntry.week_start == week_start)
            .order_by(TimeEntry.work_date, TimeEntry.id)
        ))

    def list_all(self, user_id: int) -> list[TimeEntry]:
        """Every entry for the user, grouped-ready: ordered by week, then day."""
        return list(self.db.scalars(
            select(TimeEntry)
            .where(TimeEntry.user_id == user_id)
            .order_by(TimeEntry.week_start, TimeEntry.work_date, TimeEntry.id)
        ))

    def list_between(self, user_id: int, first: date, last: date) -> list[TimeEntry]:
        """The user's entries from `first` to `last` (inclusive), in date order."""
        return list(self.db.scalars(
            select(TimeEntry)
            .where(TimeEntry.user_id == user_id, TimeEntry.work_date >= first, TimeEntry.work_date <= last)
            .order_by(TimeEntry.work_date, TimeEntry.id)
        ))

    def slot_taken(self, entry: TimeEntry, assignment_id: int | None) -> bool:
        """Whether another entry of the same user, day and type already has this assignment."""
        same = (TimeEntry.assignment_id.is_(None) if assignment_id is None
                else TimeEntry.assignment_id == assignment_id)
        return self.db.scalar(select(exists().where(
            TimeEntry.user_id == entry.user_id, TimeEntry.work_date == entry.work_date,
            TimeEntry.entry_type == entry.entry_type, same, TimeEntry.id != entry.id,
        ))) or False

    def unassigned_work_since(self, cutoff: date) -> list[tuple[TimeEntry, User]]:
        """Work entries dated `cutoff` or later with hours, no assignment and not marked internal,
        on a day the person had an assignment (so the hours may belong to a client), oldest first."""
        active = exists().where(
            Assignment.user_id == TimeEntry.user_id, Assignment.start_date <= TimeEntry.work_date,
            or_(Assignment.end_date.is_(None), Assignment.end_date >= TimeEntry.work_date),
        )
        rows = self.db.execute(
            select(TimeEntry, User).join(User, TimeEntry.user_id == User.id)
            .where(and_(TimeEntry.assignment_id.is_(None), TimeEntry.internal.is_(False),
                        TimeEntry.entry_type == EntryType.WORK,
                        TimeEntry.minutes > 0, TimeEntry.work_date >= cutoff, active))
            .order_by(TimeEntry.work_date, TimeEntry.user_id, TimeEntry.id)
        ).all()
        return [(e, u) for e, u in rows]

    def replace_unsubmitted(self, user_id: int, week_start: date, entries: list[TimeEntry]) -> None:
        """Make the week's NOT-submitted entries exactly `entries`, in one transaction; submitted
        entries are untouched. An entry keeps its row (id, admin override) when one with the same
        day, assignment and type exists: its hours and note are updated in place. Idempotent."""
        def slot(e: TimeEntry) -> tuple:
            return e.work_date, e.assignment_id, e.entry_type
        current = {slot(e): e for e in self.db.scalars(select(TimeEntry).where(
            TimeEntry.user_id == user_id, TimeEntry.week_start == week_start, TimeEntry.submission_id.is_(None)))}
        wanted = {slot(e): e for e in entries}
        for key, row in current.items():
            if key not in wanted:
                self.db.delete(row)
        self.db.flush()  # free the slots before new rows take them
        for key, entry in wanted.items():
            row = current.get(key)
            if row is None:
                self.db.add(entry)
            else:
                row.minutes, row.note, row.internal = entry.minutes, entry.note, entry.internal
        self.db.commit()

    def approved_between(self, user_ids: list[int], first: date, last: date) -> list[TimeEntry]:
        """Entries of approved submissions for these users within first..last, in date order."""
        if not user_ids:
            return []
        return list(self.db.scalars(
            select(TimeEntry).join(TimesheetSubmission, TimeEntry.submission_id == TimesheetSubmission.id)
            .where(TimeEntry.user_id.in_(user_ids), TimeEntry.work_date >= first, TimeEntry.work_date <= last,
                   TimesheetSubmission.status == TimesheetStatus.APPROVED)
            .order_by(TimeEntry.work_date, TimeEntry.id)
        ))

    def approved_for_assignments(self, assignment_ids: list[int], first: date, last: date,
                                 also_submission_ids: tuple[int, ...] = ()) -> list[TimeEntry]:
        """Entries linked to these assignments within first..last whose submission is approved (or
        is one of `also_submission_ids`, counted as if approved), in date order."""
        if not assignment_ids:
            return []
        counted = TimesheetSubmission.status == TimesheetStatus.APPROVED
        if also_submission_ids:
            counted = counted | TimesheetSubmission.id.in_(also_submission_ids)
        return list(self.db.scalars(
            select(TimeEntry).join(TimesheetSubmission, TimeEntry.submission_id == TimesheetSubmission.id)
            .where(TimeEntry.assignment_id.in_(assignment_ids), TimeEntry.work_date >= first,
                   TimeEntry.work_date <= last, counted)
            .order_by(TimeEntry.work_date, TimeEntry.id)
        ))

    def unapproved_days(self, assignment_ids: list[int], first: date, last: date) -> list[tuple[int, date]]:
        """(assignment, day) pairs within first..last with hours not approved yet (not submitted,
        or submitted and waiting or sent back), in date order."""
        if not assignment_ids:
            return []
        rows = self.db.execute(
            select(TimeEntry.assignment_id, TimeEntry.work_date)
            .outerjoin(TimesheetSubmission, TimeEntry.submission_id == TimesheetSubmission.id)
            .where(TimeEntry.assignment_id.in_(assignment_ids), TimeEntry.work_date >= first,
                   TimeEntry.work_date <= last, TimeEntry.minutes > 0,
                   or_(TimeEntry.submission_id.is_(None), TimesheetSubmission.status != TimesheetStatus.APPROVED))
            .distinct().order_by(TimeEntry.work_date, TimeEntry.assignment_id)
        ).all()
        return [(a, d) for a, d in rows]

    def submission_assignment_ids(self, submission_id: int) -> list[int]:
        """The assignments the submission's entries are linked to."""
        return sorted(set(self.db.scalars(select(TimeEntry.assignment_id).where(
            TimeEntry.submission_id == submission_id, TimeEntry.assignment_id.is_not(None)))))

    def release_entries(self, submission_id: int) -> None:
        """Unlink a sent-back submission's entries so they become editable again (not committed)."""
        self.db.execute(update(TimeEntry).where(TimeEntry.submission_id == submission_id).values(submission_id=None))

    # ---- submissions
    def get_submission(self, submission_id: int) -> TimesheetSubmission | None:
        return self.db.get(TimesheetSubmission, submission_id)

    def list_submissions_for_week(self, user_id: int, week_start: date) -> list[TimesheetSubmission]:
        return list(self.db.scalars(
            select(TimesheetSubmission)
            .where(TimesheetSubmission.user_id == user_id, TimesheetSubmission.week_start == week_start)
            .order_by(TimesheetSubmission.id)
        ))

    def list_submissions(self, user_id: int) -> list[TimesheetSubmission]:
        return list(self.db.scalars(
            select(TimesheetSubmission).where(TimesheetSubmission.user_id == user_id).order_by(TimesheetSubmission.id)
        ))

    def list_submissions_overlapping(
        self, user_id: int, first: date, last: date, statuses: tuple[str, ...]
    ) -> list[TimesheetSubmission]:
        """Submissions whose days touch the `first`..`last` range, oldest first."""
        return list(self.db.scalars(
            select(TimesheetSubmission)
            .where(
                TimesheetSubmission.user_id == user_id,
                TimesheetSubmission.status.in_(statuses),
                TimesheetSubmission.first_day <= last,
                TimesheetSubmission.last_day >= first,
            )
            .order_by(TimesheetSubmission.first_day, TimesheetSubmission.id)
        ))

    def get_draft(self, user_id: int, week_start: date) -> TimesheetSubmission | None:
        return self.db.scalar(select(TimesheetSubmission).where(
            TimesheetSubmission.user_id == user_id,
            TimesheetSubmission.week_start == week_start,
            TimesheetSubmission.status == TimesheetStatus.DRAFT,
        ).limit(1))

    def list_submissions_with_users(
        self, statuses: tuple[str, ...], user_id: int | None = None
    ) -> list[tuple[TimesheetSubmission, User]]:
        """Oldest submission first, so nothing waits longest."""
        q = (
            select(TimesheetSubmission, User)
            .join(User, TimesheetSubmission.user_id == User.id)
            .where(TimesheetSubmission.status.in_(statuses))
        )
        if user_id is not None:
            q = q.where(TimesheetSubmission.user_id == user_id)
        rows = self.db.execute(q.order_by(TimesheetSubmission.submitted_at, TimesheetSubmission.id)).all()
        return [(s, u) for s, u in rows]

    def get_submission_with_user(self, submission_id: int) -> tuple[TimesheetSubmission, User] | None:
        row = self.db.execute(
            select(TimesheetSubmission, User)
            .join(User, TimesheetSubmission.user_id == User.id)
            .where(TimesheetSubmission.id == submission_id)
        ).first()
        return (row[0], row[1]) if row else None

    def add_submission(self, submission: TimesheetSubmission) -> TimesheetSubmission:
        self.db.add(submission)
        self.db.commit()
        self.db.refresh(submission)
        return submission

    # ---- screenshots
    def get_attachment(self, attachment_id: int) -> TimesheetAttachment | None:
        return self.db.get(TimesheetAttachment, attachment_id)

    def find_attachment_by_hash(self, submission_id: int, sha256: str) -> TimesheetAttachment | None:
        return self.db.scalar(select(TimesheetAttachment).where(
            TimesheetAttachment.submission_id == submission_id, TimesheetAttachment.image_sha256 == sha256
        ))

    def count_attachments_with_path(self, image_path: str) -> int:
        """How many rows point at a file — a sent-back submission and the next draft can share one."""
        return int(self.db.scalar(
            select(func.count(TimesheetAttachment.id)).where(TimesheetAttachment.image_path == image_path)
        ) or 0)

    def add_attachment(self, attachment: TimesheetAttachment) -> TimesheetAttachment:
        self.db.add(attachment)
        self.db.commit()
        self.db.refresh(attachment)
        return attachment

    def delete_attachment(self, attachment: TimesheetAttachment) -> None:
        self.db.delete(attachment)
        self.db.commit()

    def save(self, obj: object | None = None) -> None:
        self.db.commit()
        if obj is not None:
            self.db.refresh(obj)
