"""Course rules: which courses are active, and validated course saves."""

from sqlmodel import Session

from app.database import courses as db_courses
from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.course import Course, CourseData
from app.models.tee import Tee


def get_courses(session: Session, include_inactive: bool = False) -> list[Course]:
    """Courses sorted by name, then newest year first.

    A course is re-entered each year its layout or ratings change, so only
    the latest year of each course name is active.
    """
    courses = db_courses.get_courses(session)
    if not include_inactive:
        latest: dict[str, Course] = {}
        for course in courses:
            if course.name not in latest or course.year > latest[course.name].year:
                latest[course.name] = course
        courses = list(latest.values())
    return sorted(courses, key=lambda course: (course.name, -course.year))


def get_course(session: Session, course_id: int) -> Course:
    """The course with its tracks, tees and holes in order.

    Raises NotFoundError if the course doesn't exist.
    """
    course_db = db_courses.get_course(session, course_id)
    if course_db is None:
        raise NotFoundError("Course not found")

    course_db.tracks.sort(key=lambda track: track.id)
    for track in course_db.tracks:
        track.tees.sort(key=lambda tee: tee.id)
        for tee in track.tees:
            tee.holes.sort(key=lambda hole: hole.number)
    return course_db


def get_tee(session: Session, tee_id: int) -> Tee:
    """The tee with its holes in order. Raises NotFoundError if it doesn't exist."""
    tee_db = db_courses.get_tee(session, tee_id)
    if tee_db is None:
        raise NotFoundError("Tee not found")
    tee_db.holes.sort(key=lambda hole: hole.number)
    return tee_db


def validate_course_data(
    session: Session, course_data: CourseData, exclude_course_id: int | None = None
) -> None:
    """Raises ConflictError if another course has the same name and year, and
    ValidationError if a new track or tee has children with ids (they would be
    moved from another course)."""
    duplicate = db_courses.find_course_by_name_and_year(
        session,
        name=course_data.name,
        year=course_data.year,
        exclude_course_id=exclude_course_id,
    )
    if duplicate:
        raise ConflictError(
            f"Course '{course_data.name} ({course_data.year})' already exists"
        )

    _check_children_of_new_items_are_new(course_data)

    # TODO: Check whether rounds exist on this course already - stop update? update rounds?


def _check_children_of_new_items_are_new(course_data: CourseData) -> None:
    """A new course, track or tee can only contain new records: an id would
    move an existing track, tee or hole into it (#407)."""

    def check(parent, kind: str, children, child_kind: str) -> None:
        if parent.id is None and any(child.id is not None for child in children):
            raise ValidationError(f"A new {kind}'s {child_kind} can't have ids")

    check(course_data, "course", course_data.tracks, "tracks")
    for track in course_data.tracks:
        check(track, "track", track.tees, "tees")
        for tee in track.tees:
            check(tee, "tee", tee.holes, "holes")


def _check_ids_belong_to_course(
    session: Session, course_id: int, course_data: CourseData
) -> None:
    """Each track, tee or hole id must name one that is already in the same
    place: a track of this course, a tee of that track, a hole of that tee.
    The upsert would otherwise change it and move it here from another course,
    track or tee (#413).

    Raises NotFoundError if the record doesn't exist, ValidationError if it is
    elsewhere. New tracks and tees hold only new records
    (`_check_children_of_new_items_are_new`), so their children are skipped.
    """
    course_db = db_courses.get_course(session, course_id)
    tracks_db = {track.id: track for track in course_db.tracks}
    for track in course_data.tracks:
        if track.id is None:
            continue
        track_db = tracks_db.get(track.id)
        if track_db is None:
            if not db_courses.get_tracks_by_id(session, [track.id]):
                raise NotFoundError(f"Track (id={track.id}) not found")
            raise ValidationError(f"Track (id={track.id}) belongs to another course")

        tees_db = {tee.id: tee for tee in track_db.tees}
        for tee in track.tees:
            if tee.id is None:
                continue
            tee_db = tees_db.get(tee.id)
            if tee_db is None:
                if db_courses.get_tee(session, tee.id) is None:
                    raise NotFoundError(f"Tee (id={tee.id}) not found")
                raise ValidationError(f"Tee (id={tee.id}) belongs to another track")

            hole_ids = {hole.id for hole in tee_db.holes}
            for hole in tee.holes:
                if hole.id is None or hole.id in hole_ids:
                    continue
                if db_courses.get_hole(session, hole.id) is None:
                    raise NotFoundError(f"Hole (id={hole.id}) not found")
                raise ValidationError(f"Hole (id={hole.id}) belongs to another tee")


def create_course(session: Session, course_data: CourseData) -> Course:
    """Validates and saves a course with its tracks, tees and holes.

    Raises ValidationError if the course, or any track, tee or hole, has an
    id: creating never changes an existing record (#407).
    """
    if course_data.id is not None:
        raise ValidationError("A new course can't have an id")
    validate_course_data(session, course_data)
    return _save_course(session, course_data)


def update_course(session: Session, course_id: int, course_data: CourseData) -> Course:
    """Validates and saves changes to a course with its tracks, tees and holes.

    Raises NotFoundError if the course, or a track, tee or hole referenced by
    id, doesn't exist, and ValidationError if the data names another course;
    nothing is saved then.
    """
    if db_courses.get_course(session, course_id) is None:
        raise NotFoundError("Course not found")
    if course_data.id not in (None, course_id):
        raise ValidationError("Course id doesn't match the URL")
    course_data = course_data.model_copy(update={"id": course_id})
    validate_course_data(session, course_data, exclude_course_id=course_id)
    _check_ids_belong_to_course(session, course_id, course_data)
    return _save_course(session, course_data)


def delete_course(session: Session, course_id: int) -> None:
    """Raises NotFoundError if the course doesn't exist."""
    if db_courses.delete_course(session, course_id) is None:
        raise NotFoundError("Course not found")
    session.commit()
    # TODO: Delete linked resources (tracks, tees, holes, etc.)


def _save_course(session: Session, course_data: CourseData) -> Course:
    """Everything is committed together: if any record is missing, the upsert
    raises NotFoundError before the commit and nothing is saved."""
    course_db = db_courses.upsert_course(session, course_data)
    session.commit()
    session.refresh(course_db)
    return course_db
