from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import HTTPException
from sqlmodel import Session

from app.dependencies import get_current_active_user, get_sql_db_session
from app.models.course import CourseData, CourseRead, CourseReadWithTracks
from app.models.responses import OkResponse
from app.models.tee import TeeReadWithHoles
from app.models.user import User
from app.services import courses as courses_service

router = APIRouter(prefix="/courses", tags=["Courses"])


@router.get("/", response_model=list[CourseRead])
def read_courses(
    *,
    session: Session = Depends(get_sql_db_session),
    include_inactive: bool = Query(default=False),
):
    return courses_service.get_courses(session, include_inactive=include_inactive)


@router.get("/{course_id}", response_model=CourseReadWithTracks)
def read_course(*, session: Session = Depends(get_sql_db_session), course_id: int):
    return courses_service.get_course(session, course_id)


@router.post("/", response_model=CourseRead)
def create_course(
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
    return courses_service.create_course(session, course_data)


@router.put("/{course_id}", response_model=CourseRead)
def update_course(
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
    return courses_service.update_course(session, course_id, course_data)


@router.delete("/{course_id}", response_model=OkResponse)
def delete_course(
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
    courses_service.delete_course(session, course_id)
    return {"ok": True}


@router.get("/tees/{tee_id}", response_model=TeeReadWithHoles)
def read_tee(*, session: Session = Depends(get_sql_db_session), tee_id: int):
    return courses_service.get_tee(session, tee_id)
