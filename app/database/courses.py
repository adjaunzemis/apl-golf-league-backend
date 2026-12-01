from sqlmodel import Session, select

from app.database.exceptions import NotFoundError
from app.models.course import Course, CourseData, HoleData, TeeData, TrackData
from app.models.hole import Hole
from app.models.tee import Tee
from app.models.track import Track


def get_courses_by_id(session: Session, course_ids: list[int]) -> list[Course]:
    """Get courses from database with given identifiers.

    Parameters
    ----------
    session (`Session`): Database session.
    course_ids (list[int]): Course identifiers to query.

    Returns
    -------
    list[`Course`]: Courses from database.
    """
    return list(session.exec(select(Course).where(Course.id.in_(course_ids))).all())


def get_tracks_by_id(session: Session, track_ids: list[int]) -> list[Track]:
    """Get tracks from database with given identifiers.

    Parameters
    ----------
    session (`Session`): Database session.
    track_ids (list[int]): Track identifiers to query.

    Returns
    -------
    list[`Track`]: Tracks from database.
    """
    return list(session.exec(select(Track).where(Track.id.in_(track_ids))).all())


def get_tees_by_id(session: Session, tee_ids: list[int]) -> list[Tee]:
    """Get tees from database with given identifiers.

    Parameters
    ----------
    session (`Session`): Database session.
    tee_ids (list[int]): Tee identifiers to query.

    Returns
    -------
    list[`Tee`]: Tees from database.
    """
    return list(session.exec(select(Tee).where(Tee.id.in_(tee_ids))).all())


def get_holes_by_id(session: Session, hole_ids: list[int]) -> list[Hole]:
    """Get holes from database with given identifiers.

    Parameters
    ----------
    session (`Session`): Database session.
    hole_ids (list[int]): Hole identifiers to query.

    Returns
    -------
    list[`Hole`]: Holes from database.
    """
    return list(session.exec(select(Hole).where(Hole.id.in_(hole_ids))).all())


def get_holes_by_tee_id(session: Session, tee_id: int) -> list[Hole]:
    """Get holes from database for the given tee set.

    Parameters
    ----------
    tee_id (int): Tee identifier.

    Returns
    -------
    list['Hole']: Holes for this tee set from database.
    """
    return list(session.exec(select(Hole).where(Hole.tee_id == tee_id)).all())


def get_course_data_by_tee_id(
    session: Session, tee_id: int
) -> tuple[Course, Track, Tee, list[Hole]]:
    """Get course, track, tee, and hole data for the given tee set.

    Parameters
    ----------
    session (`Session`): Database session.
    tee_id (int): Tee identifier.

    Returns
    -------
    tuple[Course, Track, Tee, list[Hole]] | None: Course, track, tee, and hole data from database.
    """
    tee_db = next(iter(get_tees_by_id(session=session, tee_ids=[tee_id])), None)
    if tee_db is None:
        raise ValueError(f"Unable to find tee with id={tee_id}")

    track_db = next(
        iter(get_tracks_by_id(session=session, track_ids=[tee_db.track_id])), None
    )
    if track_db is None:
        raise ValueError(f"Unable to find track with id={tee_db.track_id}")

    course_db = next(
        iter(get_courses_by_id(session=session, course_ids=[track_db.course_id])), None
    )
    if course_db is None:
        raise ValueError(f"Unable to find course with id={track_db.course_id}")

    holes_db = get_holes_by_tee_id(session=session, tee_id=tee_id)

    return (course_db, track_db, tee_db, holes_db)


def get_courses(session: Session) -> list[Course]:
    return list(session.exec(select(Course)).all())


def get_course(session: Session, course_id: int) -> Course | None:
    return session.get(Course, course_id)


def get_tee(session: Session, tee_id: int) -> Tee | None:
    return session.get(Tee, tee_id)


def find_course_by_name_and_year(
    session: Session, name: str, year: int, exclude_course_id: int | None = None
) -> Course | None:
    query = select(Course).where(Course.name == name).where(Course.year == year)
    if exclude_course_id is not None:
        query = query.where(Course.id != exclude_course_id)
    return session.exec(query).one_or_none()


def delete_course(session: Session, course_id: int) -> Course | None:
    course_db = get_course(session, course_id)
    if course_db is None:
        return None
    session.delete(course_db)
    session.flush()
    return course_db


# Nested upserts: each raises NotFoundError if a record with a given id doesn't
# exist. Nothing is committed; the caller commits once all records are written.


def upsert_course(session: Session, course_data: CourseData) -> Course:
    """Updates/inserts a course data record."""
    if course_data.id is None:  # create new course
        course_db = Course.model_validate(course_data.model_dump(exclude={"tracks"}))
    else:  # update existing course
        course_db = session.get(Course, course_data.id)
        if not course_db:
            raise NotFoundError(f"Course (id={course_data.id}) not found")
        course_dict = course_data.model_dump(exclude_unset=True)
        for key, value in course_dict.items():
            if key != "tracks":
                setattr(course_db, key, value)
    session.add(course_db)
    session.flush()
    session.refresh(course_db)

    for track in course_data.tracks:
        upsert_track(session, track_data=track, course_id=course_db.id)

    session.refresh(course_db)
    return course_db


def upsert_track(session: Session, track_data: TrackData, course_id: int) -> Track:
    """Updates/inserts a track data record."""
    if track_data.id is None:  # create new track
        track_db = Track.model_validate(track_data.model_dump(exclude={"tees"}))
    else:  # update existing track
        track_db = session.get(Track, track_data.id)
        if not track_db:
            raise NotFoundError(f"Track (id={track_data.id}) not found")
        track_dict = track_data.model_dump(exclude_unset=True)
        for key, value in track_dict.items():
            if key != "tees":
                setattr(track_db, key, value)
    setattr(track_db, "course_id", course_id)
    session.add(track_db)
    session.flush()
    session.refresh(track_db)

    for tee in track_data.tees:
        upsert_tee(session, tee_data=tee, track_id=track_db.id)

    session.refresh(track_db)
    return track_db


def upsert_tee(session: Session, tee_data: TeeData, track_id: int) -> Tee:
    """Updates/inserts a tee data record."""
    if tee_data.id is None:  # create new tee
        tee_db = Tee.model_validate(tee_data.model_dump(exclude={"holes"}))
    else:  # update existing tee
        tee_db = session.get(Tee, tee_data.id)
        if not tee_db:
            raise NotFoundError(f"Tee (id={tee_data.id}) not found")
        tee_dict = tee_data.model_dump(exclude_unset=True)
        for key, value in tee_dict.items():
            if key != "holes":
                setattr(tee_db, key, value)
    setattr(tee_db, "track_id", track_id)
    session.add(tee_db)
    session.flush()
    session.refresh(tee_db)

    for hole in tee_data.holes:
        upsert_hole(session, hole_data=hole, tee_id=tee_db.id)

    session.refresh(tee_db)
    return tee_db


def upsert_hole(session: Session, hole_data: HoleData, tee_id: int) -> Hole:
    """Updates/inserts a hole data record."""
    if hole_data.id is None:  # create new hole
        hole_db = Hole.model_validate(hole_data)
    else:  # update existing hole
        hole_db = session.get(Hole, hole_data.id)
        if not hole_db:
            raise NotFoundError(f"Hole (id={hole_data.id}) not found")
        track_dict = hole_data.model_dump(exclude_unset=True)
        for key, value in track_dict.items():
            setattr(hole_db, key, value)
    setattr(hole_db, "tee_id", tee_id)
    session.add(hole_db)
    session.flush()
    session.refresh(hole_db)
    return hole_db


def get_hole(session: Session, hole_id: int) -> Hole | None:
    return session.get(Hole, hole_id)
