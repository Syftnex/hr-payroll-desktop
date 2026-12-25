"""Roles & permissions overrides (backend-enforced, locked core) and
the audit log (coverage, scope, filters)."""

from tests.conftest import make_employee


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
    assert login.status_code == 200, login.text
    client.cookies.clear()  # bearer-only; cookie covered in test_cookie_auth
    return {"Authorization": f"Bearer {login.json()['token']}"}, created.json()


def _matrix(client, headers):
    response = client.get("/api/roles/permissions", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _cell(matrix, capability_id, role_id):
    for group in matrix["groups"]:
        for cap in group["capabilities"]:
            if cap["id"] == capability_id:
                return cap["cells"][role_id]
    raise AssertionError(f"capability {capability_id} not in matrix")


def _set_permissions(client, auth, changes):
    return client.put("/api/roles/permissions", json={"changes": changes}, headers=auth)


def _audit(client, headers, **params):
    response = client.get("/api/audit-log", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _actions(client, headers, **params):
    return [item["action"] for item in _audit(client, headers, **params)["items"]]


def test_matrix_defaults_and_locked_core(client, auth):
    matrix = _matrix(client, auth)
    assert [role["id"] for role in matrix["roles"]] == ["admin", "operator"]
    assert matrix["can_edit"] is True
    # Historical defaults: operator prepares, admin finalizes/configures.
    assert _cell(matrix, "employees.create", "operator")["enabled"] is True
    assert _cell(matrix, "payroll.finalize", "operator")["enabled"] is False
    assert _cell(matrix, "payroll.finalize", "admin")["enabled"] is True
    assert _cell(matrix, "company.settings", "operator")["enabled"] is False
    # Locked core: admin locked on, operator locked off, not editable.
    for cap_id in ("users.manage", "roles.manage", "backup.restore", "update.manage"):
        admin_cell = _cell(matrix, cap_id, "admin")
        operator_cell = _cell(matrix, cap_id, "operator")
        assert admin_cell == {
            "enabled": True,
            "source": "locked",
            "editable": False,
            "reason": "Core administrator permission — locked on",
        }
        assert operator_cell["enabled"] is False
        assert operator_cell["source"] == "locked"
        assert operator_cell["editable"] is False
    assert _cell(matrix, "audit.view_all", "admin")["source"] == "locked"
    assert _cell(matrix, "audit.view_own", "operator")["enabled"] is True
    # Non-core cells are editable by an administrator.
    assert _cell(matrix, "payroll.finalize", "operator")["editable"] is True
    assert _cell(matrix, "employees.create", "admin")["editable"] is True


def test_operator_can_view_matrix_but_not_change_it(client, auth):
    operator, _ = _make_operator(client, auth)
    matrix = _matrix(client, operator)
    assert matrix["can_edit"] is False
    assert _cell(matrix, "payroll.finalize", "operator")["editable"] is False
    response = _set_permissions(
        client,
        operator,
        [{"role_id": "operator", "capability_id": "payroll.finalize", "enabled": True}],
    )
    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"
    assert client.get("/api/roles/permissions").status_code == 401


def test_permission_override_grants_and_revokes_backend_access(client, auth):
    operator, _ = _make_operator(client, auth)
    emp = make_employee(client, operator, name="By Operator")
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_000_000, "components": []},
        headers=operator,
    )
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=operator)
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    finalize = client.post(
        f"/api/payroll/{run_id}/finalize", json={"confirm": True}, headers=operator
    )
    assert finalize.status_code == 403

    granted = _set_permissions(
        client,
        auth,
        [{"role_id": "operator", "capability_id": "payroll.finalize", "enabled": True}],
    )
    assert granted.status_code == 200, granted.text
    assert granted.json()["applied"] == 1
    assert _cell(granted.json(), "payroll.finalize", "operator")["enabled"] is True
    finalize = client.post(
        f"/api/payroll/{run_id}/finalize", json={"confirm": True}, headers=operator
    )
    assert finalize.status_code == 200, finalize.text

    # Revoking a default operator capability blocks the backend call.
    revoked = _set_permissions(
        client,
        auth,
        [
            {
                "role_id": "operator",
                "capability_id": "employees.create",
                "enabled": False,
            }
        ],
    )
    assert revoked.status_code == 200
    blocked = client.post("/api/employees", json={"name": "Blocked"}, headers=operator)
    assert blocked.status_code == 403
    # The administrator is unaffected, and restoring the default works.
    assert make_employee(client, auth, name="By Admin")
    restored = _set_permissions(
        client,
        auth,
        [
            {
                "role_id": "operator",
                "capability_id": "employees.create",
                "enabled": True,
            }
        ],
    )
    assert restored.json()["applied"] == 1
    assert make_employee(client, operator, name="Allowed Again")


def test_admin_non_core_permission_can_be_disabled_and_recovered(client, auth):
    disabled = _set_permissions(
        client,
        auth,
        [{"role_id": "admin", "capability_id": "employees.create", "enabled": False}],
    )
    assert disabled.status_code == 200, disabled.text
    blocked = client.post("/api/employees", json={"name": "Nope"}, headers=auth)
    assert blocked.status_code == 403
    # roles.manage is locked on, so the admin can always recover.
    enabled = _set_permissions(
        client,
        auth,
        [{"role_id": "admin", "capability_id": "employees.create", "enabled": True}],
    )
    assert enabled.status_code == 200
    assert make_employee(client, auth, name="Recovered")


def test_locked_unknown_and_duplicate_changes_rejected_atomically(client, auth):
    for change in (
        {"role_id": "admin", "capability_id": "roles.manage", "enabled": False},
        {"role_id": "operator", "capability_id": "users.manage", "enabled": True},
        {"role_id": "operator", "capability_id": "backup.restore", "enabled": True},
        {"role_id": "admin", "capability_id": "audit.view_all", "enabled": False},
    ):
        response = _set_permissions(client, auth, [change])
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "permission_locked"

    unknown = _set_permissions(
        client,
        auth,
        [{"role_id": "operator", "capability_id": "nope.nope", "enabled": True}],
    )
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "unknown_permission"

    duplicate = _set_permissions(
        client,
        auth,
        [
            {"role_id": "operator", "capability_id": "leave.decide", "enabled": False},
            {"role_id": "operator", "capability_id": "leave.decide", "enabled": False},
        ],
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["code"] == "duplicate_permission_change"

    # A valid change bundled with a locked one applies neither.
    bundled = _set_permissions(
        client,
        auth,
        [
            {"role_id": "operator", "capability_id": "leave.decide", "enabled": False},
            {"role_id": "operator", "capability_id": "users.manage", "enabled": True},
        ],
    )
    assert bundled.status_code == 422
    assert _cell(_matrix(client, auth), "leave.decide", "operator")["enabled"] is True


def test_audit_log_covers_core_actions(client, auth):
    emp = make_employee(client, auth)
    client.put(
        "/api/employees/" + str(emp["id"]),
        json={"name": "Sarah Khan", "department": "Operations"},
        headers=auth,
    )
    client.post(f"/api/employees/{emp['id']}/archive", headers=auth)
    client.post(f"/api/employees/{emp['id']}/restore", headers=auth)
    imported = client.post(
        "/api/employees/import",
        files={"file": ("employees.csv", b"name,code\nImported Person,EMP-900\n")},
        headers=auth,
    )
    assert imported.json()["imported"] == 1, imported.text

    client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-01",
            "entries": [{"employee_id": emp["id"], "status": "present"}],
        },
        headers=auth,
    )
    client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-01",
            "entries": [
                {
                    "employee_id": emp["id"],
                    "status": "absent",
                    "reason": "Marked present by mistake",
                }
            ],
        },
        headers=auth,
    )

    categories = client.get("/api/leave-categories", headers=auth).json()["items"]
    annual = next(c for c in categories if c["name"] == "Annual")
    leave = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual["id"],
            "start_date": "2026-12-07",
            "end_date": "2026-12-08",
        },
        headers=auth,
    ).json()
    client.post(f"/api/leave/{leave['id']}/approve", headers=auth)
    leave2 = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual["id"],
            "start_date": "2026-12-14",
            "end_date": "2026-12-15",
        },
        headers=auth,
    ).json()
    client.post(f"/api/leave/{leave2['id']}/reject", headers=auth)

    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_000_000, "components": []},
        headers=auth,
    )
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    # Imported employee has no salary structure: acknowledge to finalize.
    client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, "warnings_acknowledged": True},
        headers=auth,
    )
    line = next(item for item in run["lines"] if item["employee_id"] == emp["id"])
    client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={
            "line_id": line["id"],
            "description": "Correction",
            "amount_minor": 10_000,
        },
        headers=auth,
    )
    client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payment",
        json={"paid_status": "paid", "paid_date": "2026-12-31"},
        headers=auth,
    )

    client.put("/api/company", json={"phone": "+92-300-0000000"}, headers=auth)
    operator, operator_user = _make_operator(client, auth)
    client.put(
        f"/api/users/{operator_user['id']}", json={"role": "admin"}, headers=auth
    )
    # The role change revoked the operator session; sign in again + out.
    login = client.post(
        "/api/auth/login",
        json={"username": "operator", "password": "operator-pass"},
    )
    assert login.status_code == 200
    operator = {"Authorization": f"Bearer {login.json()['token']}"}
    notifications = client.get("/api/notifications", headers=auth).json()["items"]
    if notifications:
        client.post(f"/api/notifications/{notifications[0]['id']}/read", headers=auth)
    client.post("/api/auth/logout", headers=operator)
    failed = client.post(
        "/api/auth/login", json={"username": "admin", "password": "wrong-password"}
    )
    assert failed.status_code == 401

    backup = client.post("/api/backup", json={}, headers=auth)
    assert backup.status_code == 200, backup.text
    restored = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", backup.content)},
        data={"confirm": "true"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    # Restore invalidated the session; sign in again for the audit log.
    from tests.conftest import relogin

    auth = relogin(client)
    actions = _actions(client, auth, limit=1000)
    for expected in (
        "auth.setup",
        "employee.create",
        "employee.update",
        "employee.archive",
        "employee.restore",
        "employee.import",
        "attendance.correction",
        "leave.create",
        "leave.approve",
        "leave.reject",
        "payroll.create",
        "payroll.finalize",
        "payroll.adjustment",
        "payroll.payment",
        "settings.company_update",
        "user.create",
        "user.role_change",
        "auth.login",
        "auth.logout",
        "auth.login_failed",
        "backup.restore",
    ):
        assert expected in actions, f"{expected} missing from {actions}"
    if notifications:
        assert "notification.read" in actions

    entry = next(
        item
        for item in _audit(client, auth, action="employee.create")["items"]
        if item["entity_id"] == str(emp["id"])
    )
    assert entry["actor"] == "admin"
    assert entry["actor_role"] == "admin"
    assert entry["entity_type"] == "employee"
    assert "Sarah Khan" in entry["summary"]
    assert entry["created_at"].endswith("Z")


def test_audit_backup_create_and_permission_update_logged(client, auth):
    backup = client.post("/api/backup", json={}, headers=auth)
    assert backup.status_code == 200
    assert "backup.create" in _actions(client, auth)
    _set_permissions(
        client,
        auth,
        [{"role_id": "operator", "capability_id": "payroll.finalize", "enabled": True}],
    )
    items = _audit(client, auth, action="roles.permission_update")["items"]
    assert len(items) == 1
    assert "payroll.finalize" in items[0]["summary"]
    assert items[0]["entity_id"] == "operator:payroll.finalize"


def test_audit_scope_operator_sees_only_own_entries(client, auth):
    operator, _ = _make_operator(client, auth)
    make_employee(client, auth, name="Admin Made")
    make_employee(client, operator, name="Operator Made")

    own = _audit(client, operator, limit=1000)
    assert own["scope"] == "own"
    assert own["items"]
    assert {item["actor"] for item in own["items"]} == {"operator"}
    assert any("Operator Made" in item["summary"] for item in own["items"])
    assert not any("Admin Made" in item["summary"] for item in own["items"])
    # An actor filter cannot widen own-scope.
    widened = _audit(client, operator, actor="admin", limit=1000)
    assert widened["items"] == []
    assert widened["filters"]["actors"] == ["operator"]

    full = _audit(client, auth, limit=1000)
    assert full["scope"] == "all"
    assert {"admin", "operator"} <= {item["actor"] for item in full["items"]}
    assert client.get("/api/audit-log").status_code == 401

    # Revoking audit.view_own (and view_all is already off) denies access.
    _set_permissions(
        client,
        auth,
        [{"role_id": "operator", "capability_id": "audit.view_own", "enabled": False}],
    )
    denied = client.get("/api/audit-log", headers=operator)
    assert denied.status_code == 403
    assert denied.json()["code"] == "forbidden"


def test_audit_filters_and_search(client, auth):
    emp = make_employee(client, auth, name="Filter Person")
    client.post(f"/api/employees/{emp['id']}/archive", headers=auth)

    by_action = _audit(client, auth, action="employee.archive")
    assert by_action["total"] == 1
    assert by_action["items"][0]["entity_id"] == str(emp["id"])
    by_entity = _audit(client, auth, entity_type="employee", limit=1000)
    assert by_entity["items"]
    assert {item["entity_type"] for item in by_entity["items"]} == {"employee"}
    by_search = _audit(client, auth, search="Filter Person")
    assert by_search["total"] >= 2
    by_actor = _audit(client, auth, actor="admin", limit=1000)
    assert {item["actor"] for item in by_actor["items"]} == {"admin"}
    assert "employee.create" in by_action["filters"]["actions"]
    assert "employee" in by_action["filters"]["entity_types"]
    paged = _audit(client, auth, limit=1, offset=1)
    assert len(paged["items"]) == 1
    assert paged["total"] > 1
