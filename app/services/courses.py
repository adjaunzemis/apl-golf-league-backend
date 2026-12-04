"""Course rules: which courses are active, and validated course saves."""

from sqlmodel import Session

from app.database import courses as db_courses
from app.exceptions import ConflictError, NotFoundError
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
    """Raises ConflictError if another course has the same name and year."""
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

    # TODO: Check that existing (id != None) items exist
    # TODO: Check that children of new (id = None) items are also new (id = None)
    # TODO: Check whether rounds exist on this course already - stop update? update rounds?


def create_course(session: Session, course_data: CourseData) -> Course:
    """Validates and saves a course with its tracks, tees and holes."""
    validate_course_data(session, course_data)
    return _save_course(session, course_data)


def update_course(session: Session, course_id: int, course_data: CourseData) -> Course:
    """Validates and saves changes to a course with its tracks, tees and holes.

    Raises NotFoundError if the course, or a track, tee or hole referenced by
    id, doesn't exist; nothing is saved then.
    """
    if db_courses.get_course(session, course_id) is None:
        raise NotFoundError("Course not found")
    validate_course_data(session, course_data, exclude_course_id=course_id)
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
