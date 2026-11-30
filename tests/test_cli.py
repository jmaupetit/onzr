"""Onzr CLI tests."""

import json
import logging
import pydoc
import re
from contextlib import contextmanager
from os import getenv, stat
from pathlib import Path
from time import sleep
from unittest.mock import MagicMock, patch

import click
import pytest
import uvicorn
import vlc
import yaml

import onzr
from onzr.cli import ExitCodes, cli
from onzr.deezer import DeezerClient
from onzr.exceptions import OnzrConfigurationError
from onzr.models.core import Collection
from tests.factories import (
    AlbumShortFactory,
    ArtistShortFactory,
    DeezerSongFactory,
    DeezerSongResponseFactory,
    PlaylistShortFactory,
    TrackShortFactory,
)

# Test fixtures
artists_collection: Collection = ArtistShortFactory.batch(2)
albums_collection: Collection = AlbumShortFactory.batch(2)
playlists_collection: Collection = PlaylistShortFactory.batch(2)
tracks_collection: Collection = TrackShortFactory.batch(2)

# System exit codes
SYSTEM_EXIT_1 = 1
SYSTEM_EXIT_2 = 2


def test_require_server_command_wrapper(configured_cli_runner):
    """Test the `require_server` decorator."""
    result = configured_cli_runner.invoke(cli, ["state"])
    assert result.exit_code == ExitCodes.SERVER_DOWN
    assert "❌ Onzr server is down, run `onzr serve` first." in result.stdout


def test_command_help(cli_runner):
    """Test the `onzr --help` command."""
    result = cli_runner.invoke(cli, ["--help"])
    assert result.exit_code == ExitCodes.OK


def test_openapi_command(test_server, configured_cli_runner):
    """Test the `onzr openapi` command."""
    result = configured_cli_runner.invoke(cli, ["openapi"])
    assert result.exit_code == ExitCodes.OK

    schema = json.loads(result.stdout)
    assert "openapi" in schema


def test_init_command_without_input(cli_runner, settings_file):
    """Test the `onzr init` command without ARL input."""
    assert settings_file.exists() is False

    # No ARL setting is provided
    result = cli_runner.invoke(cli, ["init"])
    assert result.exit_code == SYSTEM_EXIT_1

    # Base configuration exists but without ARL setting
    assert settings_file.exists() is True

    # Dist file and its initial copy should be identical
    dist = Path(onzr.__file__).parent / Path(f"{settings_file.name}.dist")
    assert dist.exists()
    assert dist.read_text() == settings_file.read_text()


def test_init_command(cli_runner, settings_file):
    """Test the `onzr init` command."""
    assert settings_file.exists() is False

    result = cli_runner.invoke(cli, ["init"], input="fake-arl")
    assert result.exit_code == ExitCodes.OK

    # Settings file should exist now
    assert settings_file.exists() is True

    # SETTINGS_FILE should be updated compared to the distributed template
    settings_dist = Path(onzr.__file__).parent / Path(f"{settings_file.name}.dist")
    assert settings_dist.exists()
    # Only the ARL line should be set, commented default settings are kept
    assert settings_file.read_text() == settings_dist.read_text().replace(
        "# ARL:", "ARL: fake-arl", 1
    )


def test_init_command_does_not_overwrite_settings(cli_runner, settings_file):
    """Test the `onzr init` command does not overwrite existing settings."""
    assert settings_file.exists() is False

    # Get most recent modification time
    result = cli_runner.invoke(cli, ["init"], input="fake-arl")
    original_stat = stat(settings_file)

    # Re-run the `init` command without reset mode shouldn't touch settings
    result = cli_runner.invoke(cli, ["init"], input="fake-arl")
    assert result.exception is not None
    assert isinstance(result.exception, OnzrConfigurationError)
    assert (
        result.exception.args[0]
        == f"Configuration file '{settings_file}' already exists!"
    )
    assert original_stat == stat(settings_file)


def test_config_command_no_config_file(cli_runner, settings_file):
    """Test the `onzr config` command when the configuration file does not exist."""
    assert settings_file.exists() is False

    result = cli_runner.invoke(cli, ["config"])
    assert result.exit_code == ExitCodes.INCOMPLETE_CONFIGURATION
    assert "Configuration file does not exist, use `onzr init` first." in result.stdout


def test_config_command(configured_cli_runner, settings_file):
    """Test the `onzr config` command."""
    assert settings_file.exists() is True

    # Mock click.edit function
    click.edit = MagicMock(return_value=0)

    # Get configuration file path
    result = configured_cli_runner.invoke(cli, ["config", "-p"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout.split("\n")[0] == str(settings_file)
    click.edit.assert_not_called()

    # Display configuration
    result = configured_cli_runner.invoke(cli, ["config"])
    assert result.exit_code == ExitCodes.OK
    with settings_file.open() as s:
        assert yaml.safe_load(result.stdout) == yaml.safe_load(s)
    click.edit.assert_not_called()

    # Edit configuration
    result = configured_cli_runner.invoke(cli, ["config", "-e"])
    assert result.exit_code == ExitCodes.OK
    click.edit.assert_called_once()


def test_search_command_with_no_argument(configured_cli_runner):
    """Test the `onzr search` without any argument."""
    result = configured_cli_runner.invoke(cli, ["search"])
    assert result.exit_code == ExitCodes.INVALID_ARGUMENTS


@pytest.mark.parametrize("option", ("artist", "album", "track", "playlist"))
def test_search_command_with_no_match(configured_cli_runner, monkeypatch, option):
    """Test the `onzr search` command with no match."""

    def search(*args, **kwargs):
        """Monkeypatch search."""
        return []

    monkeypatch.setattr(DeezerClient, "search", search)

    result = configured_cli_runner.invoke(cli, ["search", f"--{option}", "foo"])
    assert result.exit_code == ExitCodes.NOT_FOUND
    assert "No match found" in result.stdout

    # Nothing is printed when only ids are expected
    result = configured_cli_runner.invoke(
        cli, ["search", f"--{option}", "foo", "--ids"]
    )
    assert result.exit_code == ExitCodes.NOT_FOUND
    assert result.stdout == ""


@pytest.mark.parametrize(
    "option,results",
    (
        ("artist", artists_collection),
        ("album", albums_collection),
        ("track", tracks_collection),
        ("playlist", playlists_collection),
    ),
)
def test_search_command(configured_cli_runner, monkeypatch, option, results):
    """Test the `onzr search` command."""

    def search(*args, **kwargs):
        """Monkeypatch search."""
        return results

    monkeypatch.setattr(DeezerClient, "search", search)

    result = configured_cli_runner.invoke(cli, ["search", f"--{option}", "foo"])
    assert result.exit_code == ExitCodes.OK
    # The table is printed once
    assert result.stdout.count("Search results") == 1

    # Test ids option
    result = configured_cli_runner.invoke(
        cli, ["search", f"--{option}", "foo", "--ids"]
    )
    assert result.exit_code == ExitCodes.OK
    expected = "".join([f"{r.id}\n" for r in results])
    assert result.stdout == expected

    # Test first option
    result = configured_cli_runner.invoke(
        cli, ["search", f"--{option}", "foo", "--ids", "--first"]
    )
    assert result.exit_code == ExitCodes.OK
    expected = f"{results[0].id}\n"
    assert result.stdout == expected


def test_artist_command_with_no_id(configured_cli_runner):
    """Test the `onzr artist` command with no ID."""
    result = configured_cli_runner.invoke(cli, ["artists"])
    assert result.exit_code == SYSTEM_EXIT_2


def test_artist_command(configured_cli_runner, monkeypatch):
    """Test the `onzr artist` command."""
    # One should choose one type of result
    result = configured_cli_runner.invoke(cli, ["artist", "1", "--no-top"])
    assert result.exit_code == ExitCodes.INVALID_ARGUMENTS

    top_collection = TrackShortFactory.batch(3)

    def artist(*args, **kwargs):
        """Monkeypatch artist."""
        if kwargs.get("radio"):
            return tracks_collection
        elif kwargs.get("top"):
            return top_collection
        elif kwargs.get("albums"):
            return albums_collection

    monkeypatch.setattr(DeezerClient, "artist", artist)

    # Default using an argument
    result = configured_cli_runner.invoke(cli, ["artist", "1"])
    assert result.exit_code == ExitCodes.OK
    result = configured_cli_runner.invoke(cli, ["artist", "--ids", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{t.id}\n" for t in top_collection])

    # Top using an argument
    result = configured_cli_runner.invoke(cli, ["artist", "--ids", "--top", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{t.id}\n" for t in top_collection])

    # Top using stdin
    for input in ["1", " 1", " 1 ", "1 "]:
        result = configured_cli_runner.invoke(
            cli, ["artist", "--ids", "--top", "-"], input=input
        )
        assert result.exit_code == ExitCodes.OK
        assert result.stdout == "".join([f"{t.id}\n" for t in top_collection])

    # Radio
    result = configured_cli_runner.invoke(cli, ["artist", "--ids", "--radio", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{t.id}\n" for t in tracks_collection])

    # Albums
    result = configured_cli_runner.invoke(cli, ["artist", "--ids", "--albums", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{a.id}\n" for a in albums_collection])


def test_album_command(configured_cli_runner, monkeypatch):
    """Test the `onzr album` command."""

    def album(*args, **kwargs):
        """Monkeypatch album."""
        return tracks_collection

    monkeypatch.setattr(DeezerClient, "album", album)

    # Standard run
    result = configured_cli_runner.invoke(cli, ["album", "1"])
    assert result.exit_code == ExitCodes.OK

    # Display only track ids
    result = configured_cli_runner.invoke(cli, ["album", "--ids", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{t.id}\n" for t in tracks_collection])

    # Use stdin
    for input in ["1", " 1", " 1 ", "1 "]:
        result = configured_cli_runner.invoke(cli, ["album", "--ids", "-"], input=input)
        assert result.exit_code == ExitCodes.OK
        assert result.stdout == "".join([f"{t.id}\n" for t in tracks_collection])


def test_playlist_command(configured_cli_runner, monkeypatch):
    """Test the `onzr playlist` command."""
    playlist_one = PlaylistShortFactory.build(
        user="John Doe",
        tracks=TrackShortFactory.batch(3),
    )

    monkeypatch.setattr(DeezerClient, "playlist", lambda x, y: playlist_one)

    # Standard run
    result = configured_cli_runner.invoke(cli, ["playlist", "1"])
    assert result.exit_code == ExitCodes.OK

    # Display only track ids
    result = configured_cli_runner.invoke(cli, ["playlist", "--ids", "1"])
    assert result.exit_code == ExitCodes.OK
    assert result.stdout == "".join([f"{t.id}\n" for t in playlist_one.tracks])

    # Use stdin
    for input in ["1", " 1", " 1 ", "1 "]:
        result = configured_cli_runner.invoke(
            cli, ["playlist", "--ids", "-"], input=input
        )
        assert result.exit_code == ExitCodes.OK
        assert result.stdout == "".join([f"{t.id}\n" for t in playlist_one.tracks])

    # Empty playlist
    empty = PlaylistShortFactory.build(user="John Doe", tracks=None)
    monkeypatch.setattr(DeezerClient, "playlist", lambda x, y: empty)

    result = configured_cli_runner.invoke(cli, ["playlist", "1"])
    assert result.exit_code == ExitCodes.INVALID_ARGUMENTS
    assert "This playlist contains no tracks" in result.stdout


def test_mix_command(configured_cli_runner, monkeypatch):
    """Test the `onzr mix` command."""

    def search(*args, **kwargs) -> Collection:
        """Monkeypatch search."""
        return artists_collection

    monkeypatch.setattr(DeezerClient, "search", search)

    deep_collection: Collection = TrackShortFactory.batch(2)

    def artist(*args, **kwargs) -> Collection | None:
        """Monkeypatch artist."""
        if kwargs.get("radio"):
            return deep_collection
        elif kwargs.get("top"):
            return tracks_collection
        return None

    monkeypatch.setattr(DeezerClient, "artist", artist)

    # Standard mix
    result = configured_cli_runner.invoke(cli, ["mix", "foo", "bar"])
    assert result.exit_code == ExitCodes.OK

    result = configured_cli_runner.invoke(cli, ["mix", "foo", "bar", "--ids"])
    assert result.exit_code == ExitCodes.OK
    # As tracks are shuffled, we need to sort them
    assert sorted(result.stdout.split()) == sorted(
        [f"{t.id}" for t in tracks_collection] * 2
    )

    # Deep mix
    result = configured_cli_runner.invoke(cli, ["mix", "foo", "bar", "--deep"])
    assert result.exit_code == ExitCodes.OK

    result = configured_cli_runner.invoke(cli, ["mix", "foo", "bar", "--ids", "--deep"])
    assert result.exit_code == ExitCodes.OK
    # As tracks are shuffled, we need to sort them
    assert sorted(result.stdout.split()) == sorted(
        [f"{t.id}" for t in deep_collection] * 2
    )


def test_my_playlists_command(configured_cli_runner, monkeypatch, deezer_user):
    """Test the `onzr my playlists` command."""
    playlists = PlaylistShortFactory.batch(
        2, user=deezer_user.name, tracks=TrackShortFactory.batch(2)
    )
    monkeypatch.setattr(
        DeezerClient, "user_playlists", lambda *args, **kwargs: playlists
    )

    # Standard run
    result = configured_cli_runner.invoke(cli, ["my", "playlists"])
    assert result.exit_code == ExitCodes.OK
    assert f"{deezer_user.name}'s playlists" in result.stdout

    # Display only playlist ids
    result = configured_cli_runner.invoke(cli, ["my", "playlists", "--ids"])
    assert result.exit_code == ExitCodes.OK
    expected = "".join([f"{p.id}\n" for p in playlists])
    assert result.stdout == expected


def test_my_artists_command(configured_cli_runner, monkeypatch, deezer_user):
    """Test the `onzr my artists` command."""
    artists = ArtistShortFactory.batch(2)

    monkeypatch.setattr(DeezerClient, "user_artists", lambda *args, **kwargs: artists)

    # Standard run
    result = configured_cli_runner.invoke(cli, ["my", "artists"])
    assert result.exit_code == ExitCodes.OK
    # The table is printed once
    assert result.stdout.count(f"{deezer_user.name}'s artists") == 1

    # Display only artist ids
    result = configured_cli_runner.invoke(cli, ["my", "artists", "--ids"])
    assert result.exit_code == ExitCodes.OK
    expected = "".join([f"{a.id}\n" for a in artists])
    assert result.stdout == expected


@pytest.mark.parametrize(
    "env,expected",
    [({}, "-R"), ({"PAGER": "more"}, None), ({"LESS": "FRX"}, "FRX")],
)
def test_pager_keeps_colors(
    configured_cli_runner, monkeypatch, deezer_user, env, expected
):
    """Test the pager keeps colors, unless the user configured their pager."""
    monkeypatch.delenv("LESS", raising=False)
    monkeypatch.delenv("PAGER", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    # Record the LESS environment variable when the pager is called
    less = []
    monkeypatch.setattr(pydoc, "pager", lambda content: less.append(getenv("LESS")))
    monkeypatch.setattr(
        DeezerClient,
        "user_artists",
        lambda *args, **kwargs: ArtistShortFactory.batch(2),
    )

    result = configured_cli_runner.invoke(cli, ["my", "artists"])
    assert result.exit_code == ExitCodes.OK
    assert less == [expected]
    # The environment is restored
    assert getenv("LESS") == env.get("LESS")


def test_my_albums_command(configured_cli_runner, monkeypatch, deezer_user):
    """Test the `onzr my albums` command."""
    albums = AlbumShortFactory.batch(2)

    monkeypatch.setattr(DeezerClient, "user_albums", lambda *args, **kwargs: albums)

    # Standard run
    result = configured_cli_runner.invoke(cli, ["my", "albums"])
    assert result.exit_code == ExitCodes.OK
    # The table is printed once
    assert result.stdout.count(f"{deezer_user.name}'s albums") == 1

    # Display only album ids
    result = configured_cli_runner.invoke(cli, ["my", "albums", "--ids"])
    assert result.exit_code == ExitCodes.OK
    expected = "".join([f"{a.id}\n" for a in albums])
    assert result.stdout == expected


def test_my_tracks_command(configured_cli_runner, monkeypatch, deezer_user):
    """Test the `onzr my tracks` command."""
    tracks = TrackShortFactory.batch(2)

    monkeypatch.setattr(
        DeezerClient, "user_tracks", lambda *args, **kwargs: iter(tracks)
    )

    # Standard run
    result = configured_cli_runner.invoke(cli, ["my", "tracks"])
    assert result.exit_code == ExitCodes.OK
    # The table is printed once, with all tracks
    assert result.stdout.count(f"{deezer_user.name}'s tracks") == 1
    assert all(str(t.id) in result.stdout for t in tracks)

    # Display only track ids
    result = configured_cli_runner.invoke(cli, ["my", "tracks", "--ids"])
    assert result.exit_code == ExitCodes.OK
    expected = "".join([f"{t.id}\n" for t in tracks])
    assert result.stdout == expected


@pytest.mark.parametrize(
    "n_tracks,quiet,expected",
    [(2, False, []), (3, False, ["Rendering table…"]), (3, True, [])],
)
def test_print_collection_table_status(
    capsys, monkeypatch, settings, n_tracks, quiet, expected
):
    """Test the rendering status displayed for large tables."""
    messages = []

    @contextmanager
    def fake_status(message, *args, **kwargs):
        messages.append(message)
        yield

    monkeypatch.setattr(onzr.cli.logging_console, "status", fake_status)
    monkeypatch.setattr(settings, "CLI_TABLE_RENDERING_STATUS_MIN_ROWS", 3)

    tracks = TrackShortFactory.batch(n_tracks)
    onzr.cli.print_collection_table(tracks, title="Tracks", quiet=quiet)

    assert messages == expected
    # The table is fully printed, once
    output = capsys.readouterr().out
    assert output.count("Tracks") == 1
    assert all(str(t.id) in output for t in tracks)


@pytest.mark.parametrize("by", [None, "title"])
def test_my_tracks_command_status(configured_cli_runner, monkeypatch, deezer_user, by):
    """Test the `onzr my tracks` command shows progress while fetching tracks."""
    status = {"active": False, "entered": 0}
    fetched_while_active = []

    @contextmanager
    def fake_status(*args, **kwargs):
        status["entered"] += 1
        status["active"] = True
        try:
            yield
        finally:
            status["active"] = False

    def user_tracks(*args, **kwargs):
        # Tracks are fetched (or sorted) when the generator is consumed or during
        # the call: both should happen while the status is displayed
        fetched_while_active.append(status["active"])

        def tracks():
            fetched_while_active.append(status["active"])
            yield from TrackShortFactory.batch(2)

        return tracks()

    monkeypatch.setattr(onzr.cli.logging_console, "status", fake_status)
    monkeypatch.setattr(DeezerClient, "user_tracks", user_tracks)

    args = ["my", "tracks"] + (["--by", by] if by else [])
    result = configured_cli_runner.invoke(cli, args)
    assert result.exit_code == ExitCodes.OK
    assert status["entered"] == 1
    assert fetched_while_active == [True, True]

    # No status in quiet mode
    status["entered"] = 0
    fetched_while_active.clear()
    result = configured_cli_runner.invoke(cli, [*args, "--quiet"])
    assert result.exit_code == ExitCodes.OK
    assert status["entered"] == 0
    assert fetched_while_active == [False, False]


@pytest.mark.parametrize("by", ["album", "artist", "title"])
def test_my_tracks_command_sort_by(configured_cli_runner, monkeypatch, deezer_user, by):
    """Test the `onzr my tracks --by` option."""
    calls = []

    def user_tracks(*args, **kwargs):
        calls.append(kwargs)
        return iter(TrackShortFactory.batch(1))

    monkeypatch.setattr(DeezerClient, "user_tracks", user_tracks)

    result = configured_cli_runner.invoke(cli, ["my", "tracks", "--by", by])
    assert result.exit_code == ExitCodes.OK
    assert calls[-1]["sort_by"] == by

    # Invalid sort field
    result = configured_cli_runner.invoke(cli, ["my", "tracks", "--by", "foo"])
    assert result.exit_code != ExitCodes.OK


@pytest.mark.parametrize(
    "command,method,empty,message",
    (
        (["playlists"], "user_playlists", [], "No playlists found"),
        (
            ["playlists", "--private"],
            "user_playlists",
            [],
            "No private playlists found",
        ),
        (["artists"], "user_artists", [], "No favorite artists found"),
        (["albums"], "user_albums", [], "No favorite albums found"),
        (["tracks"], "user_tracks", iter([]), "No favorite tracks found"),
    ),
)
def test_my_commands_with_no_result(
    configured_cli_runner, monkeypatch, command, method, empty, message
):
    """Test `onzr my` commands when the user library is empty."""
    monkeypatch.setattr(DeezerClient, method, lambda *args, **kwargs: empty)

    result = configured_cli_runner.invoke(cli, ["my", *command])
    assert result.exit_code == ExitCodes.NOT_FOUND
    assert message in result.stdout

    # Nothing is printed when only ids are expected
    monkeypatch.setattr(
        DeezerClient,
        method,
        lambda *args, **kwargs: iter([]) if method == "user_tracks" else [],
    )
    result = configured_cli_runner.invoke(cli, ["my", *command, "--ids"])
    assert result.exit_code == ExitCodes.NOT_FOUND
    assert result.stdout == ""


def test_add_command(
    test_server, configured_cli_runner, configured_onzr, song_data, wait_for_requests
):
    """Test the `onzr add` command."""
    track_ids = [1, 2, -3]

    result = configured_cli_runner.invoke(cli, ["add", "--", "1", "2", "-3"])
    assert result.exit_code == ExitCodes.OK
    assert "Added 3 track(s) to queue" in result.stdout
    # Track information are fetched by the server in background threads
    wait_for_requests()
    assert [t.track_id for t in configured_onzr.queue.tracks] == track_ids

    # Pass ids via stdin
    result = configured_cli_runner.invoke(
        cli, ["add", "-"], input="\n".join(map(str, track_ids))
    )
    assert result.exit_code == ExitCodes.OK
    assert "Added 3 track(s) to queue" in result.stdout
    wait_for_requests()
    assert [t.track_id for t in configured_onzr.queue.tracks] == track_ids * 2

    # Multiple ids per line and blank lines on stdin
    result = configured_cli_runner.invoke(cli, ["add", "-"], input="1 2\n\n-3\n")
    assert result.exit_code == ExitCodes.OK
    assert "Added 3 track(s) to queue" in result.stdout
    wait_for_requests()
    assert [t.track_id for t in configured_onzr.queue.tracks] == track_ids * 3


def test_queue_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr queue` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["queue"])
    assert result.exit_code == ExitCodes.OK
    assert "Queue is empty, use onzr add to start adding tracks." in result.stdout

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    result = configured_cli_runner.invoke(cli, ["queue"])
    assert result.exit_code == ExitCodes.OK
    assert all(x in result.stdout for x in [f"🧵   {i}" for i in range(1, 4)])


def test_queue_command_pending_track(
    test_server, configured_cli_runner, configured_onzr, pending_track
):
    """Test the `onzr queue` command when a track info are not fetched yet."""
    configured_onzr.queue.add([pending_track(1)])

    result = configured_cli_runner.invoke(cli, ["queue"])
    assert result.exit_code == ExitCodes.OK
    assert "fetching… - fetching… (fetching…)" in result.stdout


def test_clear_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr clear` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["clear"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: Stopped · Queue: None / 0" in result.stdout

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    result = configured_cli_runner.invoke(cli, ["clear"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: Stopped · Queue: None / 0" in result.stdout
    assert configured_onzr.queue.is_empty


def test_now_command(
    test_server, configured_cli_runner, configured_onzr, track, responses
):
    """Test the `onzr clear` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["now"])
    assert result.exit_code == ExitCodes.OK
    assert "Nothing more has been queued" in result.stdout

    # Fill the queue
    track_ids = [1, 2, 3]
    durations = [128, 245, 142]
    configured_onzr.queue.add(
        [
            track(track_id, DURATION=duration)
            for track_id, duration in zip(track_ids, durations, strict=True)
        ]
    )
    assert len(configured_onzr.queue) == len(track_ids)

    # Still nothing to display
    result = configured_cli_runner.invoke(cli, ["now"])
    assert result.exit_code == ExitCodes.OK
    assert "Nothing more has been queued" in result.stdout

    # Nota bene:
    #
    # Mock track info response as we will refresh this info before playing. If we do
    # not mock this here, we will use the latest available response for this track
    # which corresponds to the third track (and not the first).
    responses.post(
        "http://www.deezer.com/ajax/gw-light.php",
        status=200,
        json=DeezerSongResponseFactory.build(
            error={}, results=DeezerSongFactory.build(SNG_ID=1, DURATION=128)
        ).model_dump(),
    )

    # Start playing
    configured_onzr.player.play()
    sleep(0.3)
    result = configured_cli_runner.invoke(cli, ["now"])
    assert result.exit_code == ExitCodes.OK
    assert "· (1/3)" in result.stdout
    assert "▶️" in result.stdout
    assert "Next:" in result.stdout
    assert " 00:02:08" in result.stdout


def test_now_command_follow_quit(test_server, configured_cli_runner):
    """Test the `onzr now --follow` command exits cleanly when typing `q`."""
    keys = iter([None, "x", "q"])

    @contextmanager
    def follow_keys():
        yield lambda timeout: next(keys)

    with patch("onzr.cli.follow_keys", follow_keys):
        result = configured_cli_runner.invoke(cli, ["now", "--follow"])
    assert result.exit_code == ExitCodes.OK
    assert next(keys, "exhausted") == "exhausted"


def test_now_command_follow_add_track(
    test_server, configured_cli_runner, configured_onzr, track, pending_track
):
    """Test adding a track while following does not crash the command."""
    configured_onzr.queue.add([track(1)])
    configured_onzr.queue.playing = 0

    def add_track() -> None:
        configured_onzr.queue.add([pending_track(2)])

    actions = iter([add_track, None])

    @contextmanager
    def follow_keys():
        def read_key(timeout):
            if (action := next(actions)) is None:
                return "q"
            action()
            return None

        yield read_key

    with patch("onzr.cli.follow_keys", follow_keys):
        result = configured_cli_runner.invoke(cli, ["now", "--follow"])
    assert result.exit_code == ExitCodes.OK
    assert "Next: fetching…" in result.stdout


def test_now_command_follow_ctrl_c(test_server, configured_cli_runner):
    """Test the `onzr now --follow` command exits cleanly on CTRL+C."""

    def interrupt(timeout):
        raise KeyboardInterrupt

    @contextmanager
    def follow_keys():
        yield interrupt

    with patch("onzr.cli.follow_keys", follow_keys):
        result = configured_cli_runner.invoke(cli, ["now", "--follow"])
    assert result.exit_code == ExitCodes.OK


def test_play_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr play` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["play"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.NothingSpecial

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    # Play
    result = configured_cli_runner.invoke(cli, ["play"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.player.get_state() == vlc.State.Playing
    assert configured_onzr.queue.playing == 0
    assert "Player: Playing" in result.stdout
    assert "Queue: 1 / 3" in result.stdout

    # Play an invalid track rank
    result = configured_cli_runner.invoke(cli, ["play", "--rank", "0"])
    assert result.exit_code == ExitCodes.INVALID_ARGUMENTS
    assert "Invalid rank" in result.stdout

    # Play the first track in queue
    result = configured_cli_runner.invoke(cli, ["play", "--rank", "1"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.player.get_state() == vlc.State.Playing
    assert configured_onzr.queue.playing == 0
    assert "Queue: 1 / 3" in result.stdout

    # Play the second track in queue
    result = configured_cli_runner.invoke(cli, ["play", "--rank", "2"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.player.get_state() == vlc.State.Playing
    assert configured_onzr.queue.playing == 1
    assert "Queue: 2 / 3" in result.stdout

    # Stop the player
    configured_onzr.player.stop()


def test_pause_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr pause` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["pause"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.NothingSpecial

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    # Pause without prior play event
    result = configured_cli_runner.invoke(cli, ["pause"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.NothingSpecial

    # Play
    configured_onzr.player.play()
    sleep(0.3)
    result = configured_cli_runner.invoke(cli, ["pause"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.Paused

    # Toggle
    result = configured_cli_runner.invoke(cli, ["pause"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.player.get_state() == vlc.State.Playing


def test_stop_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr stop` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["stop"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.Stopped

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    # Stop while playing
    configured_onzr.player.play()
    result = configured_cli_runner.invoke(cli, ["stop"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.Stopped


def test_next_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr next` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["next"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.NothingSpecial

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    # Play first in queue
    configured_onzr.player.play()
    sleep(0.3)
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.queue.playing == 0

    # Next
    for expected in (1, 2):
        result = configured_cli_runner.invoke(cli, ["next"])
        sleep(0.3)
        assert result.exit_code == ExitCodes.OK
        assert configured_onzr.player.is_playing() == 1
        assert configured_onzr.queue.playing == expected

    expected = 2
    result = configured_cli_runner.invoke(cli, ["next"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.queue.playing == expected


def test_previous_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr previous` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["previous"])
    assert result.exit_code == ExitCodes.OK
    assert configured_onzr.player.is_playing() == 0
    assert configured_onzr.player.get_state() == vlc.State.NothingSpecial

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    # Play first in queue
    current = 2
    configured_onzr.player.play_item_at_index(current)
    sleep(0.3)
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.queue.playing == current

    # Previous
    result = configured_cli_runner.invoke(cli, ["previous"])
    assert result.exit_code == ExitCodes.OK
    sleep(0.3)
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.queue.playing == 1

    result = configured_cli_runner.invoke(cli, ["previous"])
    assert result.exit_code == ExitCodes.OK
    sleep(0.3)
    assert configured_onzr.player.is_playing() == 1
    assert configured_onzr.queue.playing == 0


def test_serve_command(configured_cli_runner, configured_onzr):
    """Test the `onzr serve` command."""
    with (
        patch.object(uvicorn.Server, "run") as mock_run,
        patch("uvicorn.Config", spec=True) as MockConfig,
    ):
        result = configured_cli_runner.invoke(cli, ["serve"])
        assert result.exit_code == ExitCodes.OK
        MockConfig.assert_called_once_with(
            "onzr.server:app", host="localhost", port=9473, log_level=logging.INFO
        )
        assert mock_run.called

    # Test log level checking
    result = configured_cli_runner.invoke(
        cli,
        ["serve", "--log-level", "foo"],
    )
    assert result.exit_code == ExitCodes.INVALID_ARGUMENTS
    assert "Forbidden log-level" in result.stdout

    # Change defaults
    with (
        patch.object(uvicorn.Server, "run") as mock_run,
        patch("uvicorn.Config", spec=True) as MockConfig,
    ):
        result = configured_cli_runner.invoke(
            cli,
            ["serve", "--host", "127.0.0.1", "--port", 9999, "--log-level", "debug"],
        )
        assert result.exit_code == ExitCodes.OK
        MockConfig.assert_called_once_with(
            "onzr.server:app", host="127.0.0.1", port=9999, log_level=logging.DEBUG
        )
        assert mock_run.called


def test_state_command(test_server, configured_cli_runner, configured_onzr, track):
    """Test the `onzr state` command."""
    # Empty queue
    result = configured_cli_runner.invoke(cli, ["state"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: NothingSpecial · Queue: None / 0" in result.stdout

    # Fill the queue
    track_ids = [1, 2, 3]
    configured_onzr.queue.add([track(track_id) for track_id in track_ids])
    assert len(configured_onzr.queue) == len(track_ids)

    result = configured_cli_runner.invoke(cli, ["state"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: NothingSpecial · Queue: None / 3" in result.stdout

    # Start playing
    configured_onzr.player.play()
    sleep(0.3)
    result = configured_cli_runner.invoke(cli, ["state"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: Playing · Queue: 1 / 3" in result.stdout

    # Stop the player
    configured_onzr.player.stop()
    result = configured_cli_runner.invoke(cli, ["state"])
    assert result.exit_code == ExitCodes.OK
    assert "📢 Player: Stopped · Queue: 1 / 3" in result.stdout


def test_version_command(configured_cli_runner):
    """Test the `onzr version` command."""
    semver = (
        r"(?P<major>0|[1-9]\d*)"
        r"\.(?P<minor>0|[1-9]\d*)"
        r"\.(?P<patch>0|[1-9]\d*)"
        r"(?P<extras>.*)"
    )
    pattern = re.compile("🔖 Version: " + semver)
    result = configured_cli_runner.invoke(cli, ["version"])
    assert result.exit_code == ExitCodes.OK
    assert pattern.match(result.stdout)
