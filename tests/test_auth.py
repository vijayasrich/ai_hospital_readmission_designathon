"""Authentication, registration and role-permission tests (isolated temp user database)."""
from __future__ import annotations

import pytest

from readmit import auth, config


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTH_DB_PATH", tmp_path / "users.db")
    auth.ensure_demo_users()
    return tmp_path


def reg(**over):
    f = dict(full_name="Dr. Asha Rao", staff_id="EMP-5001", role="Clinician", department="Cardiology", license_no="KMC-12345",
             email="asha@citygeneral.example", phone="9876543210", username="dr.asha", password="Strong@123", confirm="Strong@123",
             access_code=config.HOSPITAL_ACCESS_CODE)
    f.update(over)
    return f


def test_demo_users_can_login_and_hash_is_not_plaintext(fresh):
    u, msg = auth.authenticate("dr.nair", "Clinician@123")
    assert u and u["role"] == "Clinician" and "password_hash" not in u
    with auth._db() as con:
        h = con.execute("SELECT password_hash, salt FROM users WHERE username='dr.nair'").fetchone()
    assert "Clinician@123" not in h["password_hash"] and len(h["salt"]) == 32


def test_wrong_password_and_unknown_user_same_message(fresh):
    assert auth.authenticate("dr.nair", "nope")[1] == auth.authenticate("ghost", "nope")[1]


def test_lockout_after_repeated_failures(fresh):
    for _ in range(config.MAX_FAILED_LOGINS):
        auth.authenticate("coord.ravi", "bad")
    u, msg = auth.authenticate("coord.ravi", "Coord@1234")  # correct password but locked
    assert u is None and "too many" in msg.lower()


def test_registration_pending_until_admin_approves(fresh):
    ok, errs = auth.register(reg())
    assert ok, errs
    u, msg = auth.authenticate("dr.asha", "Strong@123")
    assert u is None and "awaiting approval" in msg
    uid = auth.users_df().set_index("username").loc["dr.asha", "user_id"]
    auth.set_status(int(uid), "Active", "admin")
    u, _ = auth.authenticate("dr.asha", "Strong@123")
    assert u and u["staff_id"] == "EMP-5001"


@pytest.mark.parametrize("over,needle", [
    ({"access_code": "wrong"}, "access code"),
    ({"role": "Hospital Administrator"}, "valid role"),
    ({"license_no": ""}, "licence"),
    ({"password": "short1", "confirm": "short1"}, "Password needs"),
    ({"confirm": "Different@1"}, "do not match"),
    ({"email": "bad"}, "email"),
    ({"staff_id": "x"}, "Staff"),
])
def test_registration_validation(fresh, over, needle):
    ok, errs = auth.register(reg(**over))
    assert not ok and any(needle.lower() in e.lower() for e in errs)


def test_duplicate_username_and_staff_id(fresh):
    assert auth.register(reg())[0]
    assert "taken" in auth.register(reg(staff_id="EMP-5002"))[1][0]
    assert "staff ID" in auth.register(reg(username="other.user"))[1][0]


def test_role_permissions():
    assert auth.can("Clinician", "review") and auth.can("Clinician", "approve_docs")
    assert not auth.can("Care Coordinator", "review") and not auth.can("Care Coordinator", "approve_docs")
    assert auth.can("Care Coordinator", "intake") and not auth.can("Care Team Specialist", "intake")
    assert auth.can("Hospital Administrator", "manage_users") and not auth.can("Hospital Administrator", "view_patients")
    assert not auth.can(None, "review")


def test_change_and_reset_password(fresh):
    uid = auth.authenticate("coord.ravi", "Coord@1234")[0]["user_id"]
    assert not auth.change_password(uid, "wrong", "NewPass@123", "NewPass@123")[0]
    assert auth.change_password(uid, "Coord@1234", "NewPass@123", "NewPass@123")[0]
    assert auth.authenticate("coord.ravi", "NewPass@123")[0]
    temp = auth.reset_password(uid)
    assert auth.authenticate("coord.ravi", temp)[0]
