"""Onzr core tests."""

import threading
from unittest.mock import patch

import pytest
from vlc import State

from onzr.core import Onzr
from tests.factories import TrackShortFactory


@pytest.fixture
def continuous_onzr(configured_onzr, track, monkeypatch):
    """Onzr instance with continuous playing on, playing its last track."""
    monkeypatch.setattr(configured_onzr.settings, "CONTINUOUS_PLAYING", True)
    monkeypatch.setattr(
        "onzr.core.Track", lambda client, id_, background: track(id_, FALLBACK=None)
    )
    configured_onzr.queue.add([track(i, FALLBACK=None) for i in (1, 2)])
    configured_onzr.queue.playing = 1
    return configured_onzr


@pytest.fixture
def player(continuous_onzr):
    """Mocked player (its state is playing)."""
    with patch.object(continuous_onzr, "player") as mocked_player:
        mocked_player.get_state.return_value = State.Playing
        yield mocked_player


def radio(*ids):
    """Generate radio tracks."""
    return [TrackShortFactory.build(id=i, artist="foo", title=f"t{i}") for i in ids]


def queued(instance):
    """Get queued track identifiers."""
    return [t.track_id for t in instance.queue.tracks]


def test_onzr_skip_failed_next(configured_onzr, track):
    """Test failed track is skipped when it's not the last queued track."""
    configured_onzr.queue.add([track(1), track(2), track(3)])
    configured_onzr.queue.playing = 1

    with (
        patch.object(configured_onzr.player, "next") as mocked_next,
        patch.object(configured_onzr.player, "stop") as mocked_stop,
    ):
        configured_onzr._skip_failed()
    mocked_next.assert_called_once()
    mocked_stop.assert_not_called()
    assert configured_onzr._consecutive_failures == 1


def test_onzr_skip_failed_last_track(configured_onzr, track):
    """Test player stops when the last queued track fails."""
    configured_onzr.queue.add([track(1), track(2)])
    configured_onzr.queue.playing = 1

    with (
        patch.object(configured_onzr.player, "next") as mocked_next,
        patch.object(configured_onzr.player, "stop") as mocked_stop,
    ):
        configured_onzr._skip_failed()
    mocked_next.assert_not_called()
    mocked_stop.assert_called_once()


def test_onzr_skip_failed_no_playing_track(configured_onzr, track):
    """Test player stops when failing before any track has been streamed."""
    configured_onzr.queue.add([track(1), track(2)])
    assert configured_onzr.queue.playing is None

    with (
        patch.object(configured_onzr.player, "next") as mocked_next,
        patch.object(configured_onzr.player, "stop") as mocked_stop,
    ):
        configured_onzr._skip_failed()
    mocked_next.assert_not_called()
    mocked_stop.assert_called_once()


def test_onzr_skip_failed_max_consecutive_failures(configured_onzr, track, settings):
    """Test player stops after too many consecutive failures."""
    configured_onzr.queue.add([track(i) for i in range(10)])
    configured_onzr.queue.playing = 0

    with (
        patch.object(configured_onzr.player, "next") as mocked_next,
        patch.object(configured_onzr.player, "stop") as mocked_stop,
    ):
        for _ in range(settings.MAX_CONSECUTIVE_FAILURES):
            configured_onzr._skip_failed()
    assert mocked_next.call_count == settings.MAX_CONSECUTIVE_FAILURES - 1
    mocked_stop.assert_called_once()


def test_onzr_on_playing_resets_failures(configured_onzr):
    """Test the playing event resets the consecutive failures counter."""
    configured_onzr._consecutive_failures = 3
    configured_onzr._on_playing(None)
    assert configured_onzr._consecutive_failures == 0


def test_onzr_on_error_skips_in_thread(configured_onzr):
    """Test the error event handler skips the failed track from a new thread."""
    with patch("onzr.core.threading.Thread") as mocked_thread:
        configured_onzr._on_error(None)
    mocked_thread.assert_called_once_with(
        target=configured_onzr._skip_failed, daemon=True
    )
    mocked_thread.return_value.start.assert_called_once()


def test_onzr_vlc_options(deezer_user, settings):
    """Test VLC_OPTIONS setting is passed to the VLC instance."""
    settings.VLC_OPTIONS = ["--aout=alsa", "--no-video"]
    with patch("onzr.core.Instance") as mocked_instance:
        Onzr()
    mocked_instance.assert_called_once_with("--aout=alsa", "--no-video")


@pytest.mark.parametrize(
    "enabled,playing,expected",
    [(True, 1, True), (True, 0, False), (True, None, False), (False, 1, False)],
)
def test_onzr_on_playing_fills_queue(
    continuous_onzr, monkeypatch, enabled, playing, expected
):
    """Test the queue is only filled for the last track, when activated."""
    monkeypatch.setattr(continuous_onzr.settings, "CONTINUOUS_PLAYING", enabled)
    continuous_onzr.queue.playing = playing
    with patch("onzr.core.threading.Thread") as mocked_thread:
        continuous_onzr._on_playing(None)
    assert mocked_thread.called is expected


def test_onzr_continuous_playing_default(settings):
    """Test continuous playing is opt-in."""
    assert settings.CONTINUOUS_PLAYING is False
    assert settings.CONTINUOUS_PLAYING_BATCH_SIZE == 5  # noqa: PLR2004


def test_onzr_fill_queue(continuous_onzr, player):
    """Test known tracks are ignored before limiting the number of added tracks."""
    tracks = radio(2, 1, 10, 11, 12, 13, 14, 15, 16)
    # Same song, different identifier (and case)
    tracks[3] = TrackShortFactory.build(id=11, artist="FOO", title="T10")
    # Already queued song, different identifier
    seed = continuous_onzr.queue.current
    tracks[4] = TrackShortFactory.build(id=12, artist=seed.artist, title=seed.title)
    with patch.object(
        continuous_onzr.deezer, "track_radio", return_value=tracks
    ) as mocked_radio:
        assert continuous_onzr._fill_queue() is True
    mocked_radio.assert_called_once_with(2)
    assert queued(continuous_onzr) == [1, 2, 10, 13, 14, 15, 16]
    assert continuous_onzr.queue.playlist.count() == len(continuous_onzr.queue)
    player.play_item_at_index.assert_not_called()


@pytest.mark.parametrize(
    "state,resumed",
    [
        (State.Ended, True),
        (State.Error, True),
        (State.Stopped, False),
        (State.Paused, False),
    ],
)
def test_onzr_fill_queue_resume(continuous_onzr, player, state, resumed):
    """Test playing is resumed unless the user stopped or paused the player."""
    player.get_state.return_value = state
    with patch.object(continuous_onzr.deezer, "track_radio", return_value=radio(10)):
        continuous_onzr._fill_queue()
    assert queued(continuous_onzr) == [1, 2, 10]
    if resumed:
        player.play_item_at_index.assert_called_once_with(2)
    else:
        player.play_item_at_index.assert_not_called()


@pytest.mark.parametrize("change", ["clear", "replace", "add", "previous"])
def test_onzr_fill_queue_changed(continuous_onzr, player, track, change):
    """Test radio tracks are ignored if the queue changed while fetching them."""
    queue = continuous_onzr.queue
    new = track(3, FALLBACK=None)

    def track_radio(track_id):
        if change in ("clear", "replace"):
            queue.clear()
        if change in ("replace", "add"):
            queue.add([new])
        if change == "replace":
            queue.playing = 0
        if change == "previous":
            queue.playing = 0
        return radio(10)

    with patch.object(continuous_onzr.deezer, "track_radio", track_radio):
        assert continuous_onzr._fill_queue() is True
    assert 10 not in queued(continuous_onzr)  # noqa: PLR2004
    player.play_item_at_index.assert_not_called()


@pytest.mark.parametrize("result", [{"return_value": []}, {"side_effect": ValueError}])
def test_onzr_fill_queue_no_radio(continuous_onzr, player, result):
    """Test the queue is left untouched when the radio is empty or fails."""
    with patch.object(continuous_onzr.deezer, "track_radio", **result):
        assert continuous_onzr._fill_queue() is False
        # The lock has been released
        assert continuous_onzr._fill_queue() is False
        # The player stops if the last track also fails
        continuous_onzr._skip_failed()
    assert queued(continuous_onzr) == [1, 2]
    player.stop.assert_called_once()


def test_onzr_fill_queue_concurrent(continuous_onzr, player):
    """Test concurrent fills only add tracks once."""
    started, release = threading.Event(), threading.Event()

    def track_radio(track_id):
        started.set()
        release.wait(5)
        return radio(10)

    with patch.object(
        continuous_onzr.deezer, "track_radio", side_effect=track_radio
    ) as mocked_radio:
        first = threading.Thread(target=continuous_onzr._fill_queue)
        first.start()
        assert started.wait(5)
        # Ignored
        assert continuous_onzr._fill_queue() is True
        # Waits for the first one
        failed = threading.Thread(target=continuous_onzr._skip_failed)
        failed.start()
        release.set()
        first.join(5)
        failed.join(5)
    mocked_radio.assert_called_once()
    assert queued(continuous_onzr) == [1, 2, 10]
    player.stop.assert_not_called()


def test_onzr_skip_failed_fills_queue(continuous_onzr, player):
    """Test the queue is filled when the last track fails."""
    player.get_state.return_value = State.Ended
    with patch.object(continuous_onzr.deezer, "track_radio", return_value=radio(10)):
        continuous_onzr._skip_failed()
    player.play_item_at_index.assert_called_once_with(2)
    player.stop.assert_not_called()
