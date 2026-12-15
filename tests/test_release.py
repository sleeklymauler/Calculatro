"""The "Check for updates" setting on the app's side: asking GitHub for the latest release, and putting a newer one
on the panel's payloads."""

import io
import json
import time

import pytest

import calculatro.__main__ as cli
from calculatro import __version__, overlay, release
from calculatro.release import CHECK_EVERY, RETRY_FAILED, UpdateCheck, newer, parse_version
from calculatro.state import SCHEMA, GameState
from fakes import FakeSource


def test_parse_version():
    assert parse_version("1.2.3") == parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("v10.0.12") == (10, 0, 12)
    for bad in ("1.2", "1.2.3.4", "v1.2.3-rc1", "1.2.3 ", "", "vv1.2.3", "1.x.3", None, 123, ["1.2.3"]):
        assert parse_version(bad) is None, bad


def test_newer_compares_versions_as_numbers():
    assert newer("1.10.0", "1.9.9") == "1.10.0"
    assert newer("2.0.0", "1.99.99") == "2.0.0"
    assert newer("1.2.3", "1.2.3") is None
    assert newer("1.2.2", "1.2.3") is None  # a local build ahead of the release
    assert newer(None, "1.2.3") is None
    assert newer("1.2.4", "not a version") is None


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_fetch_latest_asks_github_for_the_latest_release_and_sends_only_its_version(monkeypatch):
    monkeypatch.undo()  # the real fetch_latest (conftest's no_release_check), but no network: urlopen is a stand-in
    asked = []

    def urlopen(request, timeout):
        asked.append((request, timeout))
        return Reply(json.dumps({"tag_name": "v1.4.0", "name": "Calculatro 1.4.0"}).encode())

    monkeypatch.setattr(release.urllib.request, "urlopen", urlopen)
    assert release.fetch_latest() == "1.4.0"
    [(request, timeout)] = asked
    assert request.full_url == "https://api.github.com/repos/sleeklymauler/Calculatro/releases/latest"
    assert request.get_method() == "GET" and request.data is None
    assert request.get_header("User-agent") == f"Calculatro/{__version__}"
    assert timeout == release.TIMEOUT


@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}", b'{"tag_name": "v1.4.0-beta"}', b'{"tag_name": 5}'])
def test_fetch_latest_rejects_a_reply_without_a_version(monkeypatch, body):
    monkeypatch.undo()
    monkeypatch.setattr(release.urllib.request, "urlopen", lambda request, timeout: Reply(body))
    with pytest.raises(ValueError):
        release.fetch_latest()


def test_tests_never_reach_github():
    with pytest.raises(OSError):
        release.fetch_latest()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def settle(check: UpdateCheck, enabled: bool = True) -> str | None:
    """Poll `check` once its thread has ended."""
    if check.thread is not None:
        check.thread.join(5)
    return check.poll(enabled)


def test_nothing_is_asked_while_the_setting_is_off():
    def fetch():
        raise AssertionError("asked GitHub with the setting off")

    check = UpdateCheck(fetch, current="1.0.0")
    for _ in range(3):
        assert check.poll(False) is None
    assert check.thread is None


def test_a_newer_release_is_shown_while_the_setting_is_on():
    asked = []
    check = UpdateCheck(lambda: asked.append(1) or "1.1.0", current="1.0.0", clock=Clock())
    assert check.poll(True) is None  # asked in the background
    assert settle(check) == "1.1.0"
    assert check.poll(False) is None  # turned off: hidden at once
    assert check.poll(True) == "1.1.0"  # and back, without asking again
    assert asked == [1]


def test_the_same_or_an_older_release_shows_nothing():
    for latest in ("1.0.0", "0.9.0"):
        check = UpdateCheck(lambda latest=latest: latest, current="1.0.0", clock=Clock())
        check.poll(True)
        assert settle(check) is None


def test_asked_again_a_day_later_or_an_hour_after_a_failure(capsys):
    clock, replies = Clock(), iter([OSError("offline"), OSError("still offline"), "1.1.0", "1.2.0"])

    def fetch():
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    check = UpdateCheck(fetch, current="1.0.0", clock=clock)
    check.poll(True)
    assert settle(check) is None  # offline
    clock.now += RETRY_FAILED - 1
    assert check.poll(True) is None and check.thread is None  # not yet
    clock.now += 1
    check.poll(True)
    assert settle(check) is None  # offline again: logged once
    assert capsys.readouterr().err.count("Couldn't check for a new release (OSError") == 1
    clock.now += RETRY_FAILED
    check.poll(True)
    assert settle(check) == "1.1.0"
    clock.now += CHECK_EVERY - 1
    assert check.poll(True) == "1.1.0" and check.thread is None
    clock.now += 1
    check.poll(True)
    assert settle(check) == "1.2.0"


def test_a_check_that_fails_shows_the_last_release_found():
    clock, replies = Clock(), iter(["1.1.0", ValueError("no tag")])

    def fetch():
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    check = UpdateCheck(fetch, current="1.0.0", clock=clock)
    check.poll(True)
    assert settle(check) == "1.1.0"
    clock.now += CHECK_EVERY
    check.poll(True)
    assert settle(check) == "1.1.0"


def test_outbox_puts_a_newer_release_on_every_payload():
    sent: list[dict] = []
    outbox = cli.Outbox(sent.append)
    outbox.update = "1.1.0"
    outbox.show({"id": "a"}, None)
    outbox.show(None, {"nonce": 1})
    outbox.update = None
    outbox.show({"id": "b"}, None)
    assert sent == [{"id": "a", overlay.UPDATE: "1.1.0"}, {"id": "a", "search": {"nonce": 1}, overlay.UPDATE: "1.1.0"},
                    {"id": "b"}]


def test_watch_sends_a_newer_release_while_the_states_setting_is_on():
    """Found in the background: the latest odds are sent again with it. A state with the setting off takes it off
    the payloads, and the check only runs while it's on."""
    asked = []
    check = UpdateCheck(lambda: asked.append(1) or "9.0.0", current="1.0.0")
    states = [GameState(in_run=False, id="s:1", update_check=True), GameState(in_run=False, id="s:2")]
    source = FakeSource(states[0])
    sent: list[dict] = []

    def panel(payload):
        sent.append(payload)
        if payload.get(overlay.UPDATE) and not source.queue and len(states) == 2:
            source.queue.append(states.pop())  # the player turns it off

    end = time.monotonic() + 5
    cli.run_watch(source, panel, poll_interval=0.005, updates=check,
                  stop=lambda: (len(states) == 1 and sent[-1].get("id") == "s:2") or time.monotonic() > end)
    assert [(p["id"], p.get(overlay.UPDATE)) for p in sent] == [("s:1", None), ("s:1", "9.0.0"), ("s:2", None)]
    assert asked == [1]


def test_the_setting_is_read_from_the_snapshot_and_changes_no_odds():
    assert GameState.from_json({"schema": SCHEMA, "in_run": False, "update_check": True}).update_check
    assert GameState.from_json({"schema": SCHEMA, "in_run": True, "update_check": True}).update_check
    for raw in (False, None, 1, "true"):
        assert not GameState.from_json({"schema": SCHEMA, "in_run": True, "update_check": raw}).update_check
    assert not GameState.from_json({"schema": SCHEMA, "in_run": True}).update_check
    on = GameState(in_run=True, tracked_hands=["Pair"], update_check=True)
    assert cli.odds_basis(on) == cli.odds_basis(GameState(in_run=True, tracked_hands=["Pair"]))
