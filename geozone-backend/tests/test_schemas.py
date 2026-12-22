from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.auth import RegisterRequest, TokenResponse, UserBrief
from app.schemas.user import DeleteAccountRequest, UserUpdateRequest
from app.schemas.workspace import MemberCreateRequest, WorkspaceCreateRequest


def test_register_request_normalizes_email():
    req = RegisterRequest(
        username="alice_01", email=" Alice@Example.com ", password="Passw0rd1", nickname="爱丽丝"
    )
    assert req.email == "alice@example.com"


@pytest.mark.parametrize("bad", ["ab", "has space", "中文名", "a" * 33])
def test_register_request_rejects_bad_username(bad):
    with pytest.raises(ValidationError):
        RegisterRequest(username=bad, email="a@b.com", password="Passw0rd1", nickname="n")


def test_register_request_rejects_bad_email():
    with pytest.raises(ValidationError):
        RegisterRequest(username="alice", email="not-an-email", password="Passw0rd1", nickname="n")


def test_delete_account_confirm_text():
    DeleteAccountRequest(password="x", confirm_text="DELETE")
    with pytest.raises(ValidationError):
        DeleteAccountRequest(password="x", confirm_text="delete")


def test_member_role_literal():
    MemberCreateRequest(username_or_email="bob", role="editor")
    with pytest.raises(ValidationError):
        MemberCreateRequest(username_or_email="bob", role="owner")


def test_user_update_request_limits():
    UserUpdateRequest(nickname="ok-name")
    with pytest.raises(ValidationError):
        UserUpdateRequest(nickname="x" * 65)


def test_workspace_create_name_limits():
    WorkspaceCreateRequest(name="团队空间")
    with pytest.raises(ValidationError):
        WorkspaceCreateRequest(name="")


def test_token_response_structure():
    resp = TokenResponse(
        access_token="a",
        expires_in=900,
        refresh_token="rt_x",
        user=UserBrief(id=uuid.uuid4(), username="alice", nickname="A"),
    )
    assert resp.token_type == "Bearer"
    assert resp.user.avatar_url is None
