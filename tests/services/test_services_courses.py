import pytest
from sqlmodel import Session, select

from app.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.course import Course, CourseData, HoleData, TeeData, TrackData
from app.models.tee import TeeGender
from app.models.track import Track
from app.services import courses as courses_service


def add_courses(session: Session, *name_years: tuple[str, int]) -> list[Course]:
    courses = [Course(name=name, year=year) for name, year in name_years]
    session.add_all(courses)
    session.commit()
    return courses


def course_data(**overrides) -> CourseData:
    tee = TeeData(
        name="Blue",
        gender=TeeGender.MENS,
        rating=35.5,
        slope=125,
        color="blue",
        holes=[HoleData(number=n, par=4, yardage=400, stroke_index=n) for n in (2, 1)],
    )
    return CourseData(
        **{
            "name": "Course",
            "year": 2024,
            "tracks": [TrackData(name="Front", tees=[tee])],
        }
        | overrides
    )


@pytest.fixture()
def course(session: Session) -> Course:
    return courses_service.create_course(session, course_data())


# --- Reads -----------------------------------------------------------------------


def test_get_courses_latest_year_of_each_name(session: Session):
    add_courses(session, ("Beta", 2023), ("Alpha", 2022), ("Alpha", 2024))
    courses = courses_service.get_courses(session)
    assert [(c.name, c.year) for c in courses] == [("Alpha", 2024), ("Beta", 2023)]


def test_get_courses_include_inactive_sorted(session: Session):
    add_courses(session, ("Beta", 2023), ("Alpha", 2022), ("Alpha", 2024))
    courses = courses_service.get_courses(session, include_inactive=True)
    assert [(c.name, c.year) for c in courses] == [
        ("Alpha", 2024),
        ("Alpha", 2022),
        ("Beta", 2023),
    ]


def test_get_courses_empty(session: Session):
    assert courses_service.get_courses(session) == []


def test_get_course_sorts_children(course: Course, session: Session):
    # Add a second track and tee out of order
    track = Track(name="Back", course_id=course.id)
    session.add(track)
    session.commit()

    result = courses_service.get_course(session, course.id)
    assert [t.id for t in result.tracks] == sorted(t.id for t in result.tracks)
    assert [h.number for h in result.tracks[0].tees[0].holes] == [1, 2]


def test_get_course_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Course not found"):
        courses_service.get_course(session, 99999)


def test_get_tee_sorts_holes(course: Course, session: Session):
    tee_id = course.tracks[0].tees[0].id
    assert [h.number for h in courses_service.get_tee(session, tee_id).holes] == [
        1,
        2,
    ]


def test_get_tee_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Tee not found"):
        courses_service.get_tee(session, 99999)


# --- Writes ----------------------------------------------------------------------


def test_create_course_commits_nested_records(course: Course, session: Session):
    session.rollback()
    (stored,) = session.exec(select(Course)).all()
    (track,) = stored.tracks
    (tee,) = track.tees
    assert sorted(h.number for h in tee.holes) == [1, 2]


def test_create_course_duplicate(course: Course, session: Session):
    with pytest.raises(ConflictError, match=r"Course 'Course \(2024\)' already exists"):
        courses_service.create_course(session, course_data(address="Duplicate"))
    session.rollback()
    assert len(session.exec(select(Course)).all()) == 1


def test_create_course_same_name_other_year(course: Course, session: Session):
    courses_service.create_course(session, course_data(year=2025))
    assert len(session.exec(select(Course)).all()) == 2


def test_update_course_commits(course: Course, session: Session):
    updated = courses_service.update_course(
        session, course.id, course_data(id=course.id, address="1 Main St", tracks=[])
    )
    assert updated.address == "1 Main St"
    session.rollback()
    session.expire_all()
    assert session.get(Course, course.id).address == "1 Main St"


def test_update_course_keeps_own_name_and_year(course: Course, session: Session):
    courses_service.update_course(session, course.id, course_data(id=course.id))


def test_update_course_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Course not found"):
        courses_service.update_course(session, 99999, course_data())


def test_update_course_duplicate_of_other_course(course: Course, session: Session):
    (other,) = add_courses(session, ("Other", 2024))
    with pytest.raises(ConflictError):
        courses_service.update_course(
            session, other.id, course_data(id=other.id, tracks=[])
        )


def test_update_course_missing_nested_record_saves_nothing(
    course: Course, session: Session
):
    data = course_data(
        id=course.id,
        address="Should not be saved",
        tracks=[TrackData(id=99999, name="Ghost", tees=[])],
    )
    with pytest.raises(NotFoundError, match=r"Track \(id=99999\) not found"):
        courses_service.update_course(session, course.id, data)
    session.rollback()
    session.expire_all()
    assert session.get(Course, course.id).address is None


def test_delete_course_commits(session: Session):
    (course,) = add_courses(session, ("Course", 2024))
    courses_service.delete_course(session, course.id)
    session.rollback()
    assert session.get(Course, course.id) is None


def test_delete_course_not_found(session: Session):
    with pytest.raises(NotFoundError, match="Course not found"):
        courses_service.delete_course(session, 99999)


def test_ids_come_from_the_url(course: Course, session: Session):
    """#407: a create never names a record, a new item holds only new items,
    and an update changes only the course in the URL."""
    with pytest.raises(ValidationError, match="A new course can't have an id"):
        courses_service.create_course(session, course_data(id=course.id, name="New"))

    track = TrackData(id=course.tracks[0].id, name="Front")
    with pytest.raises(ValidationError, match="A new course's tracks can't have ids"):
        courses_service.create_course(session, course_data(name="New", tracks=[track]))

    other = courses_service.create_course(session, course_data(name="Other"))
    with pytest.raises(ValidationError, match="Course id doesn't match the URL"):
        courses_service.update_course(
            session, course.id, course_data(id=other.id, tracks=[])
        )

    renamed = courses_service.update_course(
        session, course.id, course_data(name="Renamed", tracks=[])
    )
    assert (renamed.id, renamed.name) == (course.id, "Renamed")


def test_update_rejects_nested_ids_of_another_course(course: Course, session: Session):
    """#413: a track, tee or hole id must already be in the same place."""
    other = courses_service.create_course(session, course_data(name="Other"))
    other_track = other.tracks[0]
    own_track = course.tracks[0]

    track = TrackData(id=other_track.id, name="Moved")
    with pytest.raises(ValidationError, match="belongs to another course"):
        courses_service.update_course(session, course.id, course_data(tracks=[track]))

    tee = TeeData.model_validate(other_track.tees[0].model_dump() | {"holes": []})
    track = TrackData(id=own_track.id, name="Front", tees=[tee])
    with pytest.raises(ValidationError, match="belongs to another track"):
        courses_service.update_course(session, course.id, course_data(tracks=[track]))

    session.expire_all()
    assert session.get(Track, other_track.id).course_id == other.id
