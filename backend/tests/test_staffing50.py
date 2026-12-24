from collections import Counter

from dev_seed.staffing50_dataset import workforce


def test_staffing50_login_addresses_match_profile_contract():
    from app.shared.schemas import EmployeeLogin
    from dev_seed.staffing50 import identity

    addresses = {identity(person) for person in workforce()}
    assert len(addresses) == 50
    for address in addresses:
        assert EmployeeLogin(email=address, password="fixture").email == address


def test_staffing50_fixture_has_stable_complete_workforce():
    people = workforce()
    assert people == workforce()
    assert len({p["name"] for p in people}) == len(people) == 50
    assert Counter(p["family"] for p in people) == {
        "Frontend": 9, "Backend": 10, "Full-stack": 9, "QA / Testing": 6,
        "DevOps / Cloud": 6, "Data / AI": 5, "UI/UX / Business Analysis": 5,
    }
    assert Counter(p["capacity"] for p in people) == {100: 25, 50: 10, 0: 15}
    assert all(len(p["skills"]) >= 4 for p in people)
    assert all(p["hire"].year - p["birth"].year >= 18 for p in people)
    assert all(p["capacity"] == (0 if p["status"] == "ON_LEAVE" else 100 - p["allocation"])
               for p in people)
