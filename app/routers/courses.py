from http import HTTPStatus
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.database import courses as db_courses
from app.database.exceptions import NotFoundError
from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.course import (
    Course,
    CourseData,
    CourseRead,
    CourseReadWithTracks,
)
from app.models.tee import TeeReadWithHoles
from app.models.user import User

router = APIRouter(prefix="/courses", tags=["Courses"])


@router.get("/", response_model=List[CourseRead])
async def read_courses(
    *,
    session: Session = Depends(get_sql_db_session),
    include_inactive: bool = Query(default=False),
):
    courses = db_courses.get_courses(session)

    # Exclude inactive courses
    if not include_inactive:
        courses_filtered: List[Course] = []
        course_names = set([course.name for course in courses])
        for course_name in course_names:
            course_matches = list(filter(lambda c: c.name == course_name, courses))
            latest_year = max([c.year for c in course_matches])
            course_latest = list(
                filter(lambda c: c.year == latest_year, course_matches)
            )[0]
            courses_filtered.append(course_latest)
        courses = courses_filtered

    # Sort by name (ascending) then year (descending)
    courses.sort(key=lambda course: (course.name, -course.year))
    return courses


@router.get("/{course_id}", response_model=CourseReadWithTracks)
async def read_course(
    *, session: Session = Depends(get_sql_db_session), course_id: int
):
    course_db = db_courses.get_course(session, course_id)
    if not course_db:
        raise HTTPException(status_code=404, detail="Course not found")

    course_db.tracks.sort(key=lambda track: track.id)
    for track in course_db.tracks:
        track.tees.sort(key=lambda tee: tee.id)
        for tee in track.tees:
            tee.holes.sort(key=lambda hole: hole.number)
    return course_db


@router.post("/", response_model=CourseRead)
async def create_course(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    course_data: CourseData,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to create courses",
        )

    validate_course_data(session=session, course_data=course_data)

    return save_course(session=session, course_data=course_data)


@router.put("/{course_id}", response_model=CourseRead)
async def update_course(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    course_id: int,
    course_data: CourseData,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to update courses",
        )

    course_db = db_courses.get_course(session, course_id)
    if not course_db:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Course not found")

    validate_course_data(
        session=session, course_data=course_data, exclude_course_id=course_id
    )

    return save_course(session=session, course_data=course_data)


@router.delete("/{course_id}")
async def delete_course(
    *,
    session: Session = Depends(get_sql_db_session),
    current_user: User = Depends(get_current_active_user),
    course_id: int,
):
    if not current_user.is_admin:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail="User not authorized to delete courses",
        )
    course_db = db_courses.delete_course(session, course_id)
    if not course_db:
        raise HTTPException(status_code=404, detail="Course not found")
    session.commit()

    # TODO: Delete linked resources (tracks, tees, holes, etc.)

    return {"ok": True}


@router.get("/tees/{tee_id}", response_model=TeeReadWithHoles)
async def read_tee(*, session: Session = Depends(get_sql_db_session), tee_id: int):
    tee_db = db_courses.get_tee(session, tee_id)
    if not tee_db:
        raise HTTPException(status_code=404, detail="Tee not found")
    tee_db.holes.sort(key=lambda hole: hole.number)
    return tee_db


def validate_course_data(
    *,
    session: Session,
    course_data: CourseData,
    exclude_course_id: Optional[int] = None,
) -> None:
    """Raises exception if given course data is not valid for creation/update."""
    # Check if course name and year are valid
    course_db = db_courses.find_course_by_name_and_year(
        session,
        name=course_data.name,
        year=course_data.year,
        exclude_course_id=exclude_course_id,
    )
    if course_db:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Course '{course_data.name} ({course_data.year})' already exists",
        )

    # TODO: Check that existing (id != None) items exist
    # TODO: Check that children of new (id = None) items are also new (id = None)
    # TODO: Check whether rounds exist on this course already - stop update? update rounds?


def save_course(*, session: Session, course_data: CourseData) -> CourseRead:
    """Creates or updates a course with its tracks, tees and holes.

    Everything is committed together: if any record is missing, nothing is
    saved.
    """
    try:
        course_db = db_courses.upsert_course(session, course_data)
    except NotFoundError as e:
        session.rollback()
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=str(e))
    session.commit()
    session.refresh(course_db)
    return course_db
