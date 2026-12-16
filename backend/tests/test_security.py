import pytest

from app.errors import AppError
from app.security import hash_password, session_key, verify_password
from app.services.auth_service import validate_nickname, validate_password, validate_username


def test_password_hash_roundtrip_and_salt() -> None:
    first = hash_password("secret123")
    second = hash_password("secret123")
    assert first != second  # random salt
    assert first.startswith("scrypt$")
    assert verify_password("secret123", first)
    assert verify_password("secret123", second)
    assert not verify_password("wrong-password", first)
    assert not verify_password("secret123", "not-a-valid-hash")
    assert "secret123" not in first


def test_session_key_hashes_token() -> None:
    key = session_key("raw-token")
    assert key.startswith("sess:")
    assert "raw-token" not in key
    assert key == session_key("raw-token")


@pytest.mark.parametrize(
    "username",
    ["zhaoxin", "user_01", "张三丰", "abc", "a" * 20],
)
def test_validate_username_accepts(username: str) -> None:
    assert validate_username(f"  {username}  ") == username


@pytest.mark.parametrize(
    "username",
    ["ab", "a" * 21, "bad name", "bad-name", "emoji😀", ""],
)
def test_validate_username_rejects(username: str) -> None:
    with pytest.raises(AppError) as exc_info:
        validate_username(username)
    assert exc_info.value.code == "VALIDATION"


def test_validate_password_bounds() -> None:
    assert validate_password("123456") == "123456"
    assert validate_password("x" * 30) == "x" * 30
    for bad in ["12345", "x" * 31]:
        with pytest.raises(AppError):
            validate_password(bad)


def test_validate_nickname() -> None:
    assert validate_nickname(None, "fallback") == "fallback"
    assert validate_nickname("  赵欣 ", "fallback") == "赵欣"
    with pytest.raises(AppError):
        validate_nickname("", "fallback")
