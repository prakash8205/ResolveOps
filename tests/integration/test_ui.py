"""Headless UI test (Streamlit AppTest): log in as each role through the real API (TestClient, fake agent)."""
from __future__ import annotations

import pytest

from tests.integration.test_api_roles import PASSWORDS, api  # noqa: F401  (module fixture)

APP = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "resolveops/ui/app.py")


@pytest.fixture
def ui(api, monkeypatch):  # noqa: F811
    import resolveops.ui.client as client_mod
    from resolveops.api.security import limiter
    limiter.reset()
    monkeypatch.setenv("API_BASE_URL", "http://testserver")
    monkeypatch.setattr(client_mod.httpx, "Client", lambda **_: api)
    from streamlit.testing.v1 import AppTest

    def start(user: str | None = None, password: str | None = None):
        at = AppTest.from_file(APP, default_timeout=30).run()
        if user:
            at.text_input[0].input(user)
            at.text_input[1].input(password or PASSWORDS[user])
            at.button[0].click().run()
        return at
    return start


def test_bad_login_shows_error(ui):
    at = ui("manager", "wrong-password")
    assert any("Invalid username or password" in e.value for e in at.error)
    assert "token" not in at.session_state


@pytest.mark.parametrize("user,pages", [("support.engineer", ["Ask Copilot", "Bugs"]),
                                        ("developer", ["Ask Copilot", "Bugs"]),
                                        ("manager", ["Ask Copilot", "Bugs", "Approvals", "Dashboard"])])
def test_each_role_sees_its_pages(ui, user, pages):
    at = ui(user)
    assert not at.exception, at.exception
    assert at.session_state["user"]["pages"] == pages
    assert any("Ask Copilot" in h.value for h in at.header)          # first page renders
    sidebar = " ".join(m.value for m in at.sidebar.markdown)
    assert user in sidebar


def test_ask_page_round_trip(ui):
    at = ui("developer")
    at.chat_input[0].set_value("How many Alpha bugs are blocked?").run()
    assert not at.exception, at.exception
    assert at.session_state["chat"][-1]["out"]["verdict"] == "PASS"
