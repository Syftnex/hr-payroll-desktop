"""In-app notifications: event creation, per-user read state, API."""

from tests.conftest import make_employee


def _notifications(client, auth, **params):
    response = client.get("/api/notifications", params=params, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def _kinds(client, auth):
    return [item["kind"] for item in _notifications(client, auth)["items"]]


def _category_id(client, auth, name):
    items = client.get("/api/leave-categories", headers=auth).json()["items"]
    return next(c["id"] for c in items if c["name"] == name)


def _make_operator(client, auth):
    created = client.post(
        "/api/users",
        json={
            "username": "operator",
            "display_name": "Operator",
            "password": "operator-pass",
            "role": "operator",
        },
        headers=auth,
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login",
        json={"username": "operator", "password": "operator-pass"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['token']}"}


def test_notifications_require_auth(client, auth):
    assert client.get("/api/notifications").status_code == 401
    assert client.post("/api/notifications/read-all").status_code == 401


def test_leave_pending_approved_rejected_notifications(client, auth):
    emp = make_employee(client, auth)
    annual = _category_id(client, auth, "Annual")
    first = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-07",
            "end_date": "2026-12-09",
        },
        headers=auth,
    )
    assert first.status_code == 201
    items = _notifications(client, auth)["items"]
    pending = next(i for i in items if i["kind"] == "leave_pending")
    assert pending["view"] == "leave"
    assert pending["entity_type"] == "leave_request"
    assert pending["entity_id"] == first.json()["id"]
    assert pending["read"] is False
    assert "Sarah Khan" in pending["body"]

    client.post(f"/api/leave/{first.json()['id']}/approve", headers=auth)
    assert "leave_approved" in _kinds(client, auth)

    second = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-14",
            "end_date": "2026-12-15",
        },
        headers=auth,
    )
    assert second.status_code == 201
    client.post(f"/api/leave/{second.json()['id']}/reject", headers=auth)
    kinds = _kinds(client, auth)
    assert kinds.count("leave_pending") == 2
    assert "leave_rejected" in kinds


def test_payroll_draft_finalized_paid_notifications(client, auth):
    emp = make_employee(client, auth)
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_000_000, "components": []},
        headers=auth,
    )
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    draft = next(
        i
        for i in _notifications(client, auth)["items"]
        if i["kind"] == "payroll_draft_ready"
    )
    assert draft["view"] == "payroll"
    assert draft["entity_id"] == run["id"]
    assert "December 2026" in draft["body"]

    client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True},
        headers=auth,
    )
    assert "payroll_finalized" in _kinds(client, auth)

    line = run["lines"][0]
    client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payment",
        json={"paid_status": "paid", "paid_date": "2026-12-31"},
        headers=auth,
    )
    assert _kinds(client, auth).count("payroll_paid") == 1
    # Marking the same line paid again is not a new all-paid transition.
    client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payment",
        json={"paid_status": "paid", "paid_date": "2026-12-31"},
        headers=auth,
    )
    assert _kinds(client, auth).count("payroll_paid") == 1


def test_attendance_correction_and_employee_limit_notifications(client, auth):
    emp = make_employee(client, auth)
    payload = {
        "date": "2026-12-01",
        "entries": [{"employee_id": emp["id"], "status": "present"}],
    }
    client.post("/api/attendance/bulk", json=payload, headers=auth)
    assert "attendance_correction" not in _kinds(client, auth)
    payload["entries"][0] = {
        "employee_id": emp["id"],
        "status": "absent",
        "reason": "marked present by mistake",
    }
    client.post("/api/attendance/bulk", json=payload, headers=auth)
    correction = next(
        i
        for i in _notifications(client, auth)["items"]
        if i["kind"] == "attendance_correction"
    )
    assert correction["view"] == "attendance"
    assert "present -> absent" in correction["body"]

    for index in range(9):
        make_employee(client, auth, name=f"Emp {index}")
    kinds = _kinds(client, auth)
    assert kinds.count("employee_limit_reached") == 1
    limit = next(
        i
        for i in _notifications(client, auth)["items"]
        if i["kind"] == "employee_limit_reached"
    )
    assert limit["view"] == "employees"


def test_backup_due_lazy_dedupe_and_resolved_by_backup(client, auth):
    first = _notifications(client, auth)
    due = [i for i in first["items"] if i["kind"] == "backup_due"]
    assert len(due) == 1
    assert due[0]["view"] == "settings"
    # Listing again does not duplicate the same backup-due condition.
    second = _notifications(client, auth)
    assert len([i for i in second["items"] if i["kind"] == "backup_due"]) == 1

    backup = client.post("/api/backup", headers=auth)
    assert backup.status_code == 200
    after = _notifications(client, auth)
    due_after = [i for i in after["items"] if i["kind"] == "backup_due"]
    assert due_after and all(i["read"] for i in due_after)


def test_scheduled_backup_notification(client, auth, tmp_path):
    destination = tmp_path / "external-drive"
    config = client.put(
        "/api/backup/config",
        json={
            "interval_days": 3,
            "destination_dir": str(destination),
            "enabled": True,
        },
        headers=auth,
    )
    assert config.status_code == 200, config.text
    run = client.post("/api/backup/scheduled", json={}, headers=auth)
    assert run.status_code == 200 and run.json()["skipped"] is False
    scheduled = next(
        i
        for i in _notifications(client, auth)["items"]
        if i["kind"] == "backup_scheduled"
    )
    assert scheduled["view"] == "settings"
    assert str(destination) in scheduled["body"]


def test_mark_read_read_all_and_per_user_state(client, auth):
    operator = _make_operator(client, auth)
    emp = make_employee(client, auth)
    annual = _category_id(client, auth, "Annual")
    client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-07",
            "end_date": "2026-12-09",
        },
        headers=auth,
    )
    admin_items = _notifications(client, auth)["items"]
    operator_items = _notifications(client, operator)["items"]
    admin_pending = next(i for i in admin_items if i["kind"] == "leave_pending")
    operator_pending = next(i for i in operator_items if i["kind"] == "leave_pending")
    # Fan-out: each user has their own row and read state.
    assert admin_pending["id"] != operator_pending["id"]

    marked = client.post(f"/api/notifications/{admin_pending['id']}/read", headers=auth)
    assert marked.status_code == 200
    assert marked.json()["item"]["read"] is True
    operator_after = _notifications(client, operator)["items"]
    assert (
        next(i for i in operator_after if i["kind"] == "leave_pending")["read"] is False
    )
    # Another user's notification is not markable (404, not leaked).
    assert (
        client.post(
            f"/api/notifications/{operator_pending['id']}/read", headers=auth
        ).status_code
        == 404
    )

    unread = _notifications(client, auth, unread_only=True)
    assert all(not i["read"] for i in unread["items"])
    assert unread["unread_count"] == len(unread["items"])

    result = client.post("/api/notifications/read-all", headers=auth)
    assert result.status_code == 200
    assert result.json()["unread_count"] == 0
    assert _notifications(client, auth)["unread_count"] == 0
    # Operator state untouched by admin read-all.
    assert _notifications(client, operator)["unread_count"] > 0
