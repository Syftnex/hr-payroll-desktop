"""Payroll integrity: outdated drafts, paid-leave conflicts, negative net."""

from tests.conftest import make_employee


def _setup(client, auth, basic_minor=3_000_000):
    emp = make_employee(client, auth)
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": basic_minor, "components": []},
        headers=auth,
    )
    return emp


def _attendance(client, auth, emp, day, status):
    response = client.post(
        "/api/attendance/bulk",
        json={
            "date": day,
            "entries": [
                {"employee_id": emp["id"], "status": status, "reason": "test"}
            ],
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text


def _draft(client, auth):
    response = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


def _finalize(client, auth, run, **extra):
    return client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, **extra},
        headers=auth,
    )


def test_outdated_draft_cannot_finalize_until_recomputed(client, auth):
    emp = _setup(client, auth)
    _attendance(client, auth, emp, "2026-12-01", "present")
    run = _draft(client, auth)
    assert run["lines"][0]["net_minor"] == 3_000_000
    assert run["outdated"] is False

    _attendance(client, auth, emp, "2026-12-01", "absent")
    fresh = client.get(f"/api/payroll/{run['id']}", headers=auth).json()
    assert fresh["outdated"] is True

    blocked = _finalize(client, auth, run, warnings_acknowledged=True)
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "payroll_outdated"

    run = client.post(f"/api/payroll/{run['id']}/recompute", headers=auth).json()
    assert run["outdated"] is False
    assert run["lines"][0]["net_minor"] == 2_900_000
    assert _finalize(client, auth, run).status_code == 200


def test_salary_change_marks_draft_outdated(client, auth):
    emp = _setup(client, auth)
    run = _draft(client, auth)
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_100_000, "components": []},
        headers=auth,
    )
    blocked = _finalize(client, auth, run)
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "payroll_outdated"


def test_paid_leave_conflict_no_deduction_and_blocks_finalize(client, auth):
    emp = _setup(client, auth)
    _attendance(client, auth, emp, "2026-12-01", "absent")
    categories = client.get("/api/leave-categories", headers=auth).json()["items"]
    annual = next(c["id"] for c in categories if c["name"] == "Annual")
    leave = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
        },
        headers=auth,
    ).json()
    client.post(f"/api/leave/{leave['id']}/approve", headers=auth)

    run = _draft(client, auth)
    # Paid leave wins: no absence deduction.
    assert run["lines"][0]["unpaid_days"] == 0
    assert run["lines"][0]["net_minor"] == 3_000_000
    assert any("Attendance conflict" in w for w in run["warnings"])

    blocked = _finalize(client, auth, run, warnings_acknowledged=True)
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "payroll_leave_conflict"

    # Resolve the conflict, recompute, then finalize succeeds.
    _attendance(client, auth, emp, "2026-12-01", "leave")
    run = client.post(f"/api/payroll/{run['id']}/recompute", headers=auth).json()
    assert not any("Attendance conflict" in w for w in run["warnings"])
    assert run["lines"][0]["net_minor"] == 3_000_000
    assert _finalize(client, auth, run).status_code == 200


def test_negative_net_cannot_finalize_even_acknowledged(client, auth):
    emp = _setup(client, auth)
    _attendance(client, auth, emp, "2026-12-01", "absent")
    run = _draft(client, auth)
    line = run["lines"][0]
    assert line["net_minor"] == 2_900_000

    run = client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/one-time",
        json={
            "description": "Recovery",
            "kind": "deduction",
            "amount_minor": 3_200_000,
        },
        headers=auth,
    ).json()
    assert run["lines"][0]["net_minor"] == -300_000
    # Warning list refreshes immediately after the one-time deduction.
    assert any("Net pay is negative" in w for w in run["warnings"])

    blocked = _finalize(client, auth, run, warnings_acknowledged=True)
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "payroll_negative_net"
    fresh = client.get(f"/api/payroll/{run['id']}", headers=auth).json()
    assert fresh["status"] == "draft"
