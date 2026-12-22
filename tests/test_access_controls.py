"""The app has no login, so these controls are what keeps strangers out."""
import pytest

import core.api.server as server

SETTINGS = "/llm/save"  # any state-changing route


@pytest.fixture
def client(monkeypatch):
    # Stop after the access check: these tests must not touch real settings.
    monkeypatch.setitem(server.app.view_functions, server.app.url_map.bind("localhost")
                        .match(SETTINGS, method="POST")[0], lambda: "reached")
    return server.app.test_client()


def test_listens_on_this_computer_only_by_default():
    assert server.BIND_HOST == "127.0.0.1"


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:9999"},
    {"Origin": "https://evil.example"},   # older browser without Sec-Fetch-Site
    {"Origin": "null"},                   # sandboxed frame
])
def test_other_websites_cannot_change_data(client, headers):
    assert client.post(SETTINGS, headers=headers).status_code == 403


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost"},
    {"Origin": "http://localhost"},
    {},                                   # curl, Power BI
])
def test_own_pages_and_tools_still_work(client, headers):
    assert client.post(SETTINGS, headers=headers).data == b"reached"


def test_unknown_host_name_is_refused(client):
    """DNS rebinding: evil.example resolves to 127.0.0.1 in the victim's browser."""
    assert client.get("/api/travel/persons", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/travel/persons", headers={"Host": "127.0.0.1:7845"}).status_code == 200
