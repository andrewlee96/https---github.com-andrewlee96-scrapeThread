from scraper.login import SessionState, is_threads_cookie, session_state


def cookie(name: str, value: str = "x", domain: str = ".threads.com") -> dict[str, str]:
    return {"name": name, "value": value, "domain": domain}


def test_logged_in_when_threads_sessionid_present() -> None:
    state = session_state([cookie("csrftoken"), cookie("sessionid")])
    assert state == SessionState(logged_in=True, cookie_names=("csrftoken", "sessionid"))


def test_not_logged_in_without_sessionid() -> None:
    state = session_state([cookie("csrftoken"), cookie("mid")])
    assert state == SessionState(logged_in=False, cookie_names=("csrftoken", "mid"))


def test_empty_sessionid_is_not_logged_in() -> None:
    assert not session_state([cookie("sessionid", value="")]).logged_in


def test_sessionid_from_other_site_is_ignored() -> None:
    state = session_state([cookie("sessionid", domain=".instagram.com")])
    assert state == SessionState(logged_in=False, cookie_names=())


def test_lookalike_domain_is_not_threads() -> None:
    assert not is_threads_cookie(cookie("sessionid", domain="evilthreads.com"))


def test_www_subdomain_counts_as_threads() -> None:
    assert session_state([cookie("sessionid", domain="www.threads.com")]).logged_in


def test_no_cookies_at_all() -> None:
    assert session_state([]) == SessionState(logged_in=False, cookie_names=())


def test_cookie_values_are_never_kept() -> None:
    state = session_state([cookie("sessionid", value="RAHASIA")])
    assert "RAHASIA" not in repr(state)
