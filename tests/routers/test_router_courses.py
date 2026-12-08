import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.course import Course
from app.models.hole import Hole
from app.models.tee import Tee, TeeGender
from app.models.track import Track


@pytest.mark.parametrize(
    "name, year, address, phone, website",
    [
        (
            "Test Course Name",
            2021,
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            "google.com",
        ),
        (
            "Test Course Name",
            2021,
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            None,
        ),
        (
            "Test Course Name",
            2021,
            "Test Street, Test City, ST 12345",
            None,
            "google.com",
        ),
        ("Test Course Name", 2021, None, "123-456-7890", "google.com"),
    ],
)
def test_create_course(
    client_admin: TestClient,
    name: str,
    year: int,
    address: str,
    phone: str,
    website: str,
):
    response = client_admin.post(
        "/courses/",
        json={
            "name": name,
            "year": year,
            "address": address,
            "phone": phone,
            "website": website,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED

    data = response.json()
    assert data["name"] == name
    assert data["address"] == address
    assert data["phone"] == phone
    assert data["website"] == website
    assert data["id"] is not None


def test_create_course_unauthorized(client_unauthorized: TestClient):
    response = client_unauthorized.post(
        "/courses/",
        json={
            "name": "Test Course",
            "year": 2021,
            "address": "Test Street, Test City, ST 12345",
            "phone": "123-456-7890",
            "website": "google.com",
        },
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.parametrize(
    "name, year, address, phone, website",
    [
        (None, 2021, "Test Street, Test City, ST 12345", "123-456-7890", "google.com"),
        (
            "Test Course Name",
            None,
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            "google.com",
        ),
    ],
)
def test_create_course_incomplete(
    client_admin: TestClient,
    name: str,
    year: int,
    address: str,
    phone: str,
    website: str,
):
    response = client_admin.post(
        "/courses/",
        json={
            "name": name,
            "year": year,
            "address": address,
            "phone": phone,
            "website": website,
        },
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    "name, year, address, phone, website",
    [
        (
            {"key": "value"},
            2021,
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            "google.com",
        ),
        (
            "Test Course Name",
            {"key": "value"},
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            "google.com",
        ),
        ("Test Course Name", 2021, {"key": "value"}, "123-456-7890", "google.com"),
        (
            "Test Course Name",
            2021,
            "Test Street, Test City, ST 12345",
            {"key": "value"},
            "google.com",
        ),
        (
            "Test Course Name",
            2021,
            "Test Street, Test City, ST 12345",
            "123-456-7890",
            {"key": "value"},
        ),
    ],
)
def test_create_course_invalid(
    client_admin: TestClient,
    name: str,
    year: int,
    address: str,
    phone: str,
    website: str,
):
    response = client_admin.post(
        "/courses/",
        json={
            "name": name,
            "year": year,
            "address": address,
            "phone": phone,
            "website": website,
        },
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


def test_read_courses(session: Session, client_unauthorized: TestClient):
    courses = [
        Course(
            name="Test Course 1",
            year=2021,
            address="Test Address 1",
            phone="111-111-1111",
            website="google.com",
        ),
        Course(
            name="Test Course 2",
            year=2021,
            address="Test Address 2",
            phone="222-222-2222",
            website="bing.com",
        ),
    ]
    for course in courses:
        session.add(course)
    session.commit()

    response = client_unauthorized.get("/courses/")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert len(data) == len(courses)
    for dIdx in range(len(data)):
        assert data[dIdx]["name"] == courses[dIdx].name
        assert data[dIdx]["year"] == courses[dIdx].year
        assert data[dIdx]["address"] == courses[dIdx].address
        assert data[dIdx]["phone"] == courses[dIdx].phone
        assert data[dIdx]["website"] == courses[dIdx].website
        assert data[dIdx]["id"] == courses[dIdx].id


def test_read_course(session: Session, client_unauthorized: TestClient):
    course = Course(
        name="Test Course 1",
        year=2021,
        address="Test Address 1",
        phone="111-111-1111",
        website="google.com",
    )
    session.add(course)
    session.commit()

    response = client_unauthorized.get(f"/courses/{course.id}")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["name"] == course.name
    assert data["year"] == course.year
    assert data["address"] == course.address
    assert data["phone"] == course.phone
    assert data["website"] == course.website
    assert data["id"] == course.id
    assert len(data["tracks"]) == 0


def test_delete_course(session: Session, client_admin: TestClient):
    course = Course(
        name="Test Course 1",
        year=2021,
        address="Test Address 1",
        phone="111-111-1111",
        website="google.com",
    )
    session.add(course)
    session.commit()

    response = client_admin.delete(f"/courses/{course.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    course_db = session.get(Course, course.id)
    assert course_db is None


@pytest.mark.usefixtures("base_records")
def test_read_tee(session: Session, client_unauthorized: TestClient):
    tee = Tee(
        name="Test Tee 1",
        gender=TeeGender.MENS,
        rating=72.3,
        slope=128,
        color="Blue",
        track_id=1,
    )
    session.add(tee)
    session.commit()

    response = client_unauthorized.get(f"/courses/tees/{tee.id}")
    assert response.status_code == status.HTTP_200_OK

    data = response.json()
    assert data["name"] == tee.name
    assert data["gender"] == tee.gender.label
    assert data["rating"] == tee.rating
    assert data["slope"] == tee.slope
    assert data["color"] == tee.color
    assert data["track_id"] == tee.track_id
    assert data["id"] == tee.id
    assert len(data["holes"]) == 0


def test_read_course_with_data(session: Session, client_unauthorized: TestClient):
    course = Course(
        name="Test Course",
        year=2021,
        address="Test Street, Test City, ST 12345",
        phone="123-456-7890",
        website="google.com",
    )
    session.add(course)
    session.commit()

    track = Track(name="Test Track", course_id=course.id)
    session.add(track)
    session.commit()

    tee = Tee(
        name="Test Tee",
        gender=TeeGender.MENS,
        rating=72.3,
        slope=128,
        color="Blue",
        track_id=track.id,
    )
    session.add(tee)
    session.commit()

    holes = [
        Hole(number=1, par=4, yardage=385, stroke_index=9, tee_id=tee.id),
        Hole(number=2, par=4, yardage=385, stroke_index=8, tee_id=tee.id),
        Hole(number=3, par=4, yardage=385, stroke_index=7, tee_id=tee.id),
        Hole(number=4, par=4, yardage=385, stroke_index=6, tee_id=tee.id),
        Hole(number=5, par=4, yardage=385, stroke_index=5, tee_id=tee.id),
        Hole(number=6, par=3, yardage=175, stroke_index=4, tee_id=tee.id),
        Hole(number=7, par=3, yardage=175, stroke_index=3, tee_id=tee.id),
        Hole(number=8, par=5, yardage=495, stroke_index=2, tee_id=tee.id),
        Hole(number=9, par=5, yardage=495, stroke_index=1, tee_id=tee.id),
    ]
    for hole in holes:
        session.add(hole)
    session.commit()

    response = client_unauthorized.get(f"/courses/{course.id}")
    assert response.status_code == status.HTTP_200_OK

    course_data = response.json()
    assert course_data["name"] == course.name
    assert course_data["year"] == course.year
    assert course_data["address"] == course.address
    assert course_data["phone"] == course.phone
    assert course_data["website"] == course.website
    assert course_data["id"] == course.id
    assert len(course_data["tracks"]) == 1

    track_data = course_data["tracks"][0]
    assert track_data["name"] == track.name
    assert track_data["course_id"] == track.course_id
    assert track_data["course_id"] == course.id
    assert track_data["id"] == track.id
    assert len(track_data["tees"]) == 1

    tee_data = track_data["tees"][0]
    assert tee_data["name"] == tee.name
    assert tee_data["gender"] == tee.gender.label
    assert tee_data["rating"] == tee.rating
    assert tee_data["slope"] == tee.slope
    assert tee_data["color"] == tee.color
    assert tee_data["track_id"] == tee.track_id
    assert tee_data["track_id"] == track.id
    assert tee_data["id"] == tee.id
    assert len(tee_data["holes"]) == 9

    for hIdx in range(len(tee_data["holes"])):
        hole_data = tee_data["holes"][hIdx]
        assert hole_data["number"] == holes[hIdx].number
        assert hole_data["par"] == holes[hIdx].par
        assert hole_data["yardage"] == holes[hIdx].yardage
        assert hole_data["stroke_index"] == holes[hIdx].stroke_index
        assert hole_data["tee_id"] == holes[hIdx].tee_id
        assert hole_data["tee_id"] == tee.id
        assert hole_data["id"] == holes[hIdx].id


def course_payload(**overrides) -> dict:
    payload = {
        "name": "Nested Course",
        "year": 2024,
        "address": None,
        "phone": None,
        "website": None,
        "tracks": [
            {
                "name": "Front",
                "tees": [
                    {
                        "name": "Blue",
                        "gender": TeeGender.MENS,
                        "rating": 35.5,
                        "slope": 125,
                        "color": "blue",
                        "holes": [
                            {"number": n, "par": 4, "yardage": 400, "stroke_index": n}
                            for n in (2, 1)
                        ],
                    }
                ],
            }
        ],
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def nested_course(session: Session) -> Course:
    course = Course(name="Nested Course", year=2024)
    session.add(course)
    session.flush()
    track = Track(name="Front", course_id=course.id)
    session.add(track)
    session.flush()
    tee = Tee(
        name="Blue",
        gender=TeeGender.MENS,
        rating=35.5,
        slope=125,
        color="blue",
        track_id=track.id,
    )
    session.add(tee)
    session.flush()
    session.add_all(
        [
            Hole(number=n, par=4, yardage=400, stroke_index=n, tee_id=tee.id)
            for n in (2, 1)
        ]
    )
    session.commit()
    return course


def test_create_course_with_tracks_tees_and_holes(
    session: Session, client_admin: TestClient
):
    response = client_admin.post("/courses/", json=course_payload())
    assert response.status_code == status.HTTP_201_CREATED
    course_id = response.json()["id"]

    session.rollback()  # committed changes survive a rollback
    course = session.get(Course, course_id)
    (track,) = course.tracks
    (tee,) = track.tees
    assert track.name == "Front"
    assert tee.name == "Blue"
    assert sorted(h.number for h in tee.holes) == [1, 2]


def test_create_course_duplicate(session: Session, client_admin: TestClient):
    session.add(Course(name="Nested Course", year=2024))
    session.commit()

    response = client_admin.post("/courses/", json=course_payload())
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["detail"] == "Course 'Nested Course (2024)' already exists"


def test_read_course_sorts_holes(nested_course: Course, client_admin: TestClient):
    response = client_admin.get(f"/courses/{nested_course.id}")
    assert response.status_code == status.HTTP_200_OK
    holes = response.json()["tracks"][0]["tees"][0]["holes"]
    assert [h["number"] for h in holes] == [1, 2]


def test_update_course_with_nested_data(
    nested_course: Course, session: Session, client_admin: TestClient
):
    course = nested_course
    track = course.tracks[0]
    tee = track.tees[0]
    hole = next(h for h in tee.holes if h.number == 1)

    payload = course_payload(
        id=course.id,
        address="1 Main St",
        tracks=[
            {
                "id": track.id,
                "name": "Front Nine",
                "tees": [
                    {
                        "id": tee.id,
                        "name": "Blue",
                        "gender": TeeGender.MENS,
                        "rating": 36.0,
                        "slope": 126,
                        "holes": [
                            {
                                "id": hole.id,
                                "number": 1,
                                "par": 5,
                                "yardage": 500,
                                "stroke_index": 1,
                            }
                        ],
                    }
                ],
            }
        ],
    )
    response = client_admin.put(f"/courses/{course.id}", json=payload)
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["address"] == "1 Main St"

    session.rollback()
    session.expire_all()
    course = session.get(Course, course.id)
    assert course.address == "1 Main St"
    assert course.tracks[0].name == "Front Nine"
    assert course.tracks[0].tees[0].rating == 36.0
    updated_hole = session.get(Hole, hole.id)
    assert (updated_hole.par, updated_hole.yardage) == (5, 500)


def test_update_course_keeps_own_name_and_year(
    nested_course: Course, client_admin: TestClient
):
    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(id=nested_course.id, tracks=[], website="example.com"),
    )
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["website"] == "example.com"


def test_update_course_not_found(client_admin: TestClient):
    response = client_admin.put("/courses/99999", json=course_payload(id=99999))
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Course not found"


def test_update_course_nested_track_not_found(
    nested_course: Course, client_admin: TestClient
):
    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(
            id=nested_course.id, tracks=[{"id": 99999, "name": "Ghost", "tees": []}]
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "Track (id=99999) not found"


def test_update_course_unauthorized(client_non_admin: TestClient):
    response = client_non_admin.put("/courses/1", json=course_payload(id=1))
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_read_courses_excludes_inactive(session: Session, client_admin: TestClient):
    session.add_all(
        [
            Course(name="Alpha", year=2022),
            Course(name="Alpha", year=2024),
            Course(name="Beta", year=2023),
        ]
    )
    session.commit()

    active = client_admin.get("/courses/").json()
    assert [(c["name"], c["year"]) for c in active] == [("Alpha", 2024), ("Beta", 2023)]

    everything = client_admin.get("/courses/", params={"include_inactive": True}).json()
    assert [(c["name"], c["year"]) for c in everything] == [
        ("Alpha", 2024),
        ("Alpha", 2022),
        ("Beta", 2023),
    ]


def test_delete_course_not_found(client_admin: TestClient):
    response = client_admin.delete("/courses/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_read_tee_not_found(client_admin: TestClient):
    response = client_admin.get("/courses/tees/99999")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_update_course_saves_nothing_when_nested_record_missing(
    nested_course: Course, session: Session, client_admin: TestClient
):
    # The course-level change comes first, then a missing track. The whole
    # update is committed together, so the course change is not saved either.
    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(
            id=nested_course.id,
            address="Should not be saved",
            tracks=[{"id": 99999, "name": "Ghost", "tees": []}],
        ),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND

    session.rollback()
    session.expire_all()
    assert session.get(Course, nested_course.id).address is None


# --- Pinned before moving course logic into a service (#302) ---------------------


@pytest.mark.parametrize(
    "method, url, detail",
    [
        ("delete", "/courses/99999", "Course not found"),
        ("get", "/courses/99999", "Course not found"),
        ("get", "/courses/tees/99999", "Tee not found"),
    ],
)
def test_not_found_details(
    client_admin: TestClient, method: str, url: str, detail: str
):
    response = client_admin.request(method, url)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": detail}


def test_delete_course_commits(nested_course: Course, session: Session, client_admin):
    response = client_admin.delete(f"/courses/{nested_course.id}")
    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""

    session.rollback()
    session.expire_all()
    assert session.get(Course, nested_course.id) is None


def test_update_course_unknown_id_checked_before_duplicate(
    nested_course: Course, client_admin: TestClient
):
    # The payload duplicates nested_course, but the target id doesn't exist
    response = client_admin.put("/courses/99999", json=course_payload())
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": "Course not found"}


def test_update_course_duplicate_of_other_course(
    nested_course: Course, session: Session, client_admin: TestClient
):
    other = Course(name="Other Course", year=2024)
    session.add(other)
    session.commit()

    response = client_admin.put(
        f"/courses/{other.id}", json=course_payload(id=other.id, tracks=[])
    )
    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json() == {"detail": "Course 'Nested Course (2024)' already exists"}

    session.expire_all()
    assert session.get(Course, other.id).name == "Other Course"


def test_create_course_duplicate_saves_nothing(
    nested_course: Course, session: Session, client_admin: TestClient
):
    client_admin.post("/courses/", json=course_payload(address="Duplicate"))
    session.expire_all()
    assert [c.address for c in session.exec(select(Course)).all()] == [None]


def test_read_tee_sorts_holes(nested_course: Course, client_admin: TestClient):
    tee_id = nested_course.tracks[0].tees[0].id
    response = client_admin.get(f"/courses/tees/{tee_id}")
    assert [h["number"] for h in response.json()["holes"]] == [1, 2]


# --- Ids come from the URL, never the body (#407) --------------------------------


def course_names(session: Session) -> list[str]:
    session.expire_all()
    return sorted(c.name for c in session.exec(select(Course)))


def test_create_course_with_id(
    nested_course: Course, session: Session, client_admin: TestClient
):
    """A create used to update the course the id named."""
    response = client_admin.post(
        "/courses/", json=course_payload(id=nested_course.id, name="Taken")
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new course can't have an id"}
    assert course_names(session) == ["Nested Course"]


@pytest.mark.parametrize(
    "level, detail",
    [
        ("track", "A new course's tracks can't have ids"),
        ("tee", "A new track's tees can't have ids"),
        ("hole", "A new tee's holes can't have ids"),
    ],
)
def test_create_course_with_nested_ids(
    nested_course: Course,
    session: Session,
    client_admin: TestClient,
    level: str,
    detail: str,
):
    """A create used to move the named track, tee or hole into the new course."""
    track = nested_course.tracks[0]
    tee = track.tees[0]
    payload = course_payload(name="New Course")
    new_track = payload["tracks"][0]
    new_tee = new_track["tees"][0]
    if level == "track":
        new_track["id"] = track.id
    elif level == "tee":
        new_tee["id"] = tee.id
    else:
        new_tee["holes"][0]["id"] = tee.holes[0].id

    response = client_admin.post("/courses/", json=payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": detail}
    assert course_names(session) == ["Nested Course"]


def test_update_course_with_new_track_holding_existing_tee(
    nested_course: Course, session: Session, client_admin: TestClient
):
    """The update used to move the tee into the new track."""
    tee = nested_course.tracks[0].tees[0]
    payload = course_payload(id=nested_course.id)
    payload["tracks"][0]["tees"][0]["id"] = tee.id  # the track has no id: new

    response = client_admin.put(f"/courses/{nested_course.id}", json=payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "A new track's tees can't have ids"}
    session.expire_all()
    assert session.get(Tee, tee.id).track_id == nested_course.tracks[0].id


def test_update_course_with_another_courses_id(
    nested_course: Course, session: Session, client_admin: TestClient
):
    """The update used to change the course named in the body."""
    other = Course(name="Other Course", year=2024)
    session.add(other)
    session.commit()

    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(id=other.id, name="Renamed", tracks=[]),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": "Course id doesn't match the URL"}
    assert course_names(session) == ["Nested Course", "Other Course"]


def test_update_course_without_body_id(
    nested_course: Course, session: Session, client_admin: TestClient
):
    """The update used to create a new course."""
    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(name="Renamed", tracks=[]),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == nested_course.id
    assert course_names(session) == ["Renamed"]


# --- Nested ids must belong to the course in the URL (#413) ----------------------


def tee_payload(**overrides) -> dict:
    payload = {
        "name": "Blue",
        "gender": TeeGender.MENS,
        "rating": 35.5,
        "slope": 125,
        "color": "blue",
        "holes": [],
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def other_course(session: Session) -> Course:
    """A second course with one track, tee and hole."""
    course = Course(name="Other Course", year=2024)
    session.add(course)
    session.flush()
    track = Track(name="Other Track", course_id=course.id)
    session.add(track)
    session.flush()
    tee = Tee(
        name="Other Tee",
        gender=TeeGender.MENS,
        rating=36.0,
        slope=130,
        color="red",
        track_id=track.id,
    )
    session.add(tee)
    session.flush()
    session.add(Hole(number=1, par=3, yardage=150, stroke_index=1, tee_id=tee.id))
    session.commit()
    return course


@pytest.mark.parametrize(
    "level, detail",
    [
        ("track", "Track (id={}) belongs to another course"),
        ("tee", "Tee (id={}) belongs to another track"),
        ("hole", "Hole (id={}) belongs to another tee"),
    ],
)
def test_update_course_with_another_courses_nested_id(
    nested_course: Course,
    other_course: Course,
    session: Session,
    client_admin: TestClient,
    level: str,
    detail: str,
):
    """The update used to change the named record and move it to this course."""
    own_track = nested_course.tracks[0]
    own_tee = own_track.tees[0]
    other_track = other_course.tracks[0]
    other_tee = other_track.tees[0]
    other_hole = other_tee.holes[0]
    hole = {"number": 9, "par": 5, "yardage": 500, "stroke_index": 9}
    if level == "track":
        record_id = other_track.id
        track = {"id": other_track.id, "name": "Moved", "tees": []}
    elif level == "tee":
        record_id = other_tee.id
        track = {
            "id": own_track.id,
            "name": "Front",
            "tees": [tee_payload(id=other_tee.id, name="Moved")],
        }
    else:
        record_id = other_hole.id
        track = {
            "id": own_track.id,
            "name": "Front",
            "tees": [tee_payload(id=own_tee.id, holes=[hole | {"id": other_hole.id}])],
        }

    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(id=nested_course.id, address="Not saved", tracks=[track]),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": detail.format(record_id)}
    session.rollback()
    session.expire_all()
    assert session.get(Course, nested_course.id).address is None
    assert session.get(Track, other_track.id).course_id == other_course.id
    assert session.get(Tee, other_tee.id).track_id == other_track.id
    assert session.get(Tee, other_tee.id).name == "Other Tee"
    assert session.get(Hole, other_hole.id).tee_id == other_tee.id
    assert session.get(Hole, other_hole.id).par == 3


def test_update_course_with_tee_of_another_track(
    nested_course: Course, session: Session, client_admin: TestClient
):
    """A tee can't be moved between tracks of the same course either."""
    back = Track(name="Back", course_id=nested_course.id)
    session.add(back)
    session.commit()
    front = nested_course.tracks[0]
    tee = front.tees[0]

    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(
            id=nested_course.id,
            tracks=[{"id": back.id, "name": "Back", "tees": [tee_payload(id=tee.id)]}],
        ),
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {"detail": f"Tee (id={tee.id}) belongs to another track"}
    session.expire_all()
    assert session.get(Tee, tee.id).track_id == front.id


@pytest.mark.parametrize("level", ["tee", "hole"])
def test_update_course_nested_tee_or_hole_not_found(
    nested_course: Course, client_admin: TestClient, level: str
):
    track = nested_course.tracks[0]
    tee = track.tees[0]
    if level == "tee":
        tees = [tee_payload(id=99999)]
        detail = "Tee (id=99999) not found"
    else:
        hole = {"id": 99999, "number": 9, "par": 5, "yardage": 500, "stroke_index": 9}
        tees = [tee_payload(id=tee.id, holes=[hole])]
        detail = "Hole (id=99999) not found"

    response = client_admin.put(
        f"/courses/{nested_course.id}",
        json=course_payload(
            id=nested_course.id,
            tracks=[{"id": track.id, "name": "Front", "tees": tees}],
        ),
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == {"detail": detail}
