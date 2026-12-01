"""Onzr: core module."""

import asyncio
import logging
import random
import threading
from functools import cached_property
from time import monotonic
from typing import List

from vlc import EventType, Instance, MediaList, MediaListPlayer, State

from onzr.config import get_settings

from .deezer import DeezerClient, Track
from .models.core import QueuedTrack, QueuedTracks, QueueState, ServerState

logger = logging.getLogger(__name__)


class Queue:
    """Onzr playing queue."""

    def __init__(self, player: MediaListPlayer) -> None:
        """Instantiate the tracks queue."""
        self.playing: int | None = None
        self.tracks: List[Track] = []
        self.player: MediaListPlayer = player
        # Tracks may be added from different threads
        self.lock = threading.RLock()
        self.playlist: MediaList = self._activate_new_playlist(self.player)

    def __len__(self):
        """Get queue length."""
        return len(self.tracks)

    def __getitem__(self, index: int) -> Track:
        """Get track from its queue index."""
        return self.tracks[index]

    @cached_property
    def vlc_instance(self):
        """Get VLC instance."""
        return self.player.get_instance()

    @property
    def is_empty(self):
        """Check if tracks are queued."""
        return len(self) == 0

    @property
    def current(self) -> Track | None:
        """Get the current track."""
        if self.playing is None:
            return None
        return self.tracks[self.playing]

    @property
    def is_playing_last(self) -> bool:
        """Check if the current track is the last queued track."""
        return self.playing is not None and self.playing == len(self) - 1

    @property
    def state(self) -> QueueState:
        """Get queue state."""
        return QueueState(playing=self.playing, queued=len(self))

    def _activate_new_playlist(self, player: MediaListPlayer) -> MediaList:
        """Create a new playlist and activate the media player with it."""
        playlist = self.vlc_instance.media_list_new()
        player.set_media_list(playlist)
        return playlist

    def add(self, tracks: List[Track]):
        """Add one or more tracks to queue."""
        settings = get_settings()
        with self.lock:
            start = len(self)
            self.tracks.extend(tracks)

            # Add track streaming url to the playlist
            vlc_instance = self.playlist.get_instance()
            self.playlist.lock()
            try:
                for rank in range(start, start + len(tracks), 1):
                    media = vlc_instance.media_new(
                        settings.TRACK_STREAM_URL.format(rank=rank)
                    )
                    self.playlist.add_media(media)
            finally:
                self.playlist.unlock()

    def clear(self):
        """Empty queue."""
        with self.lock:
            self.playing = None
            self.tracks = []

            # Player-related part
            if self.playlist:
                self.playlist.release()
            self.playlist = self._activate_new_playlist(self.player)

    def shuffle(self):
        """Shuffle current track list."""
        random.shuffle(self.tracks)

    def serialize(self) -> QueuedTracks:
        """Serialize queue."""
        return QueuedTracks(
            playing=self.playing,
            tracks=[
                QueuedTrack(current=self.playing == p, position=p, track=t.serialize())
                for p, t in enumerate(self.tracks)
            ],
        )


class Onzr:
    """Onzr main class that communicates with all components.

    - deezer: Deezer API client
    - player: VLC player
    - queue: Queue instance
    """

    def __init__(self) -> None:
        """Instantiate components."""
        self.settings = get_settings()

        # Deezer API client
        self.deezer: DeezerClient = DeezerClient(
            arl=self.settings.ARL,
            blowfish=self.settings.DEEZER_BLOWFISH_SECRET,
            fast=False,
            connection_pool_maxsize=self.settings.CONNECTION_POOL_MAXSIZE,
            always_fetch_release_date=self.settings.ALWAYS_FETCH_RELEASE_DATE,
        )

        # Player
        vlc_instance: Instance = Instance(*self.settings.VLC_OPTIONS)
        self.player: MediaListPlayer = vlc_instance.media_list_player_new()

        # Queue
        self.queue: Queue = Queue(player=self.player)

        # Avoid filling the queue multiple times for the same track
        self._fill_lock = threading.Lock()

        # Automatically skip tracks that cannot be played
        self._consecutive_failures: int = 0
        events = self.player.get_media_player().event_manager()
        events.event_attach(EventType.MediaPlayerEncounteredError, self._on_error)
        events.event_attach(EventType.MediaPlayerPlaying, self._on_playing)

    def _on_playing(self, event) -> None:
        """Handle a track that starts playing (called from a VLC thread).

        Reset consecutive failures counter and fill the queue (from a separate thread,
        see `_on_error`) if this is the last queued track.
        """
        self._consecutive_failures = 0
        if self.settings.CONTINUOUS_PLAYING and self.queue.is_playing_last:
            threading.Thread(target=self._fill_queue, daemon=True).start()

    def _fill_queue(self, wait: bool = False) -> bool:
        """Add tracks from the last track radio if it is the current one.

        wait (bool): wait for a running fill instead of ignoring this one

        Returns False if no track can follow the current one.
        """
        if not self._fill_lock.acquire(blocking=wait):
            return True
        try:
            return self._add_radio_tracks()
        except Exception:
            logger.exception("Cannot add radio tracks to queue")
            return False
        finally:
            self._fill_lock.release()

    def _add_radio_tracks(self) -> bool:
        """Add tracks from the current track radio (see `_fill_queue`)."""
        with self.queue.lock:
            # Nothing to do: the queue changed in the meantime
            if not self.queue.is_playing_last:
                return True
            seed = self.queue[-1]
            queued = list(self.queue.tracks)

        ids = {t.track_id for t in queued}
        # The same song may be available with different identifiers
        songs = {(t.artist.casefold(), t.title.casefold()) for t in queued}
        selected: List[int] = []
        for track in self.deezer.track_radio(seed.track_id):
            song = (track.artist.casefold(), track.title.casefold())
            if track.id in ids or song in songs:
                continue
            ids.add(track.id)
            songs.add(song)
            selected.append(track.id)
            if len(selected) == self.settings.CONTINUOUS_PLAYING_BATCH_SIZE:
                break

        with self.queue.lock:
            # Forget it: the queue changed while fetching the radio
            if not self.queue.is_playing_last or self.queue[-1] is not seed:
                return True
            if not selected:
                logger.warning("No radio track to add for track %s", seed)
                return False
            rank = len(self.queue)
            self.queue.add([Track(self.deezer, i, background=True) for i in selected])
            logger.info("Added %d radio track(s) to queue", len(selected))

        # The seed track is already over. As the player has no current track anymore,
        # `next` would play the seed again. Note that the state is "Stopped" if the
        # user stopped the player: we should not resume playing in this case.
        if self.player.get_state() in (State.Ended, State.Error):
            self.player.play_item_at_index(rank)
        return True

    def _on_error(self, event) -> None:
        """Handle player errors (called from a VLC thread).

        LibVLC functions must not be called from an event callback (this would
        deadlock), hence we skip the failed track from a separate thread.
        """
        logger.warning("Player cannot play track at rank %s", self.queue.playing)
        threading.Thread(target=self._skip_failed, daemon=True).start()

    def _skip_failed(self) -> None:
        """Play the next track after a playback failure, or stop playing."""
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.settings.MAX_CONSECUTIVE_FAILURES:
            logger.error(
                "Stop playing after %d consecutive failures",
                self._consecutive_failures,
            )
            self.player.stop()
            return
        if self.queue.playing is None or self.queue.playing >= len(self.queue) - 1:
            # Filling the queue also resumes playing
            if (
                self.settings.CONTINUOUS_PLAYING
                and self.queue.is_playing_last
                and self._fill_queue(wait=True)
            ):
                return
            logger.info("No more track to play after failure")
            self.player.stop()
            return
        logger.info("Skipping to next track")
        self.player.next()

    def state(self) -> ServerState:
        """Get Onzr state."""
        return ServerState(player=str(self.player.get_state()), queue=self.queue.state)

    async def settled_state(self) -> ServerState:
        """Get Onzr state once the player left transient states.

        After a player control action, VLC needs some time to update its state. When
        playing, it also needs to fetch the track stream from this very server (which
        updates the queue playing index), so we must not block the event loop while
        waiting.
        """
        await asyncio.sleep(self.settings.STATE_DELAY)
        deadline = monotonic() + self.settings.STATE_TIMEOUT
        while (
            self.player.get_state() in (State.Opening, State.Buffering)
            and monotonic() < deadline
        ):
            await asyncio.sleep(self.settings.STATE_POLL_INTERVAL)
        return self.state()
