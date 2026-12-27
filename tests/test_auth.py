from app.services.auth import DAYS, Auth


def test_without_a_password_nothing_is_asked():
    assert not Auth("").required


def test_session():
    clock = [1000.0]
    auth = Auth("secret", now=lambda: clock[0])
    token = auth.login("secret")
    assert token and auth.valid(token)
    assert not auth.valid(None) and not auth.valid("") and not auth.valid("x.y") and not auth.valid("ü.ü")
    expires, sign = token.split(".")
    assert not auth.valid(f"{int(expires) + 1}.{sign}")
    assert not Auth("other", now=lambda: clock[0]).valid(token)
    assert Auth("secret", now=lambda: clock[0]).valid(token)
    clock[0] += DAYS * 86400 + 1
    assert not auth.valid(token)


def test_attempt_limit():
    clock = [0.0]
    auth = Auth("secret", now=lambda: clock[0])
    for _ in range(10):
        assert auth.login("wrong") is None
    assert auth.blocked() and auth.login("secret") is None
    clock[0] = 61
    assert not auth.blocked() and auth.login("secret")
    assert auth.login("pässwörd") is None
