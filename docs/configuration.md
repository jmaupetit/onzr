Onzr can be configured either by defining environment variables or a configuration
file.

This configuration file respects general and specific rules that we will
describe in detail in the following sections.

## General rules

### Use `onzr init` to bootstrap your configuration

Onzr CLI comes with an `init` command that can help you bootstrap your configuration
(see the [tutorial](./tutorial.md)). Remember that the `onzr init` command will
generate the configuration file for you. Once generated it's up to you to
change setting values to suit your needs.

### Configuration file location

Onzr configuration file is stored inside your user's application folder.
Depending on your system, the default path is likely:

- macOS: `~/Library/Application Support/onzr/settings.yaml`
- Windows: `%appdata%\onzr\settings.yaml`, which usually expands to
  `C:\Users\<user>\AppData\Roaming\onzr\settings.yaml`
- Linux: `~/.config/onzr/settings.yaml`

### Settings can be overridden using environment variables

Every setting can be overridden by defining the corresponding environment
variable (in uppercase) prefixed by `ONZR_`, _e.g._ for the `DEBUG` setting,
you can define the `ONZR_DEBUG=true` environment variable to override the
value defined in the `settings.yaml` file.

## Configuration details

### `ARL`

This is an authentication token provided by Deezer to connect to the Deezer
gateway API.

!!! Info

    You can find this token by following [this
    guide](https://github.com/nathom/streamrip/wiki/Finding-Your-Deezer-ARL-Cookie).

---

### `QUALITY`

Default track encoding quality that will be streamed.

Default: `MP3_128`

!!! info

    Allowed values are:

    - `MP3_128`
    - `MP3_320`
    - `FLAC`

---

### `STREAM_TIMEOUT`

Connection and read timeout (in seconds) when fetching a track stream from
Deezer. If Deezer does not respond in time, the track is considered as failed
and the next track in queue will be played.

Default: `10.0`

---

### `MAX_CONSECUTIVE_FAILURES`

When a track cannot be played (_e.g._ stream not available or expired `ARL`),
Onzr automatically skips to the next track in queue. To avoid skipping the
whole queue when nothing can be played, the player stops after this number of
consecutive failures.

Default: `5`

---

### `VLC_OPTIONS`

Extra command-line options passed to the VLC player (see `vlc --help` for
available options).

Default: `[]`

!!! tip

    If tracks stutter at the beginning of each song with PipeWire (_e.g._ on
    NixOS), switch to the ALSA audio output:

    ```yaml
    VLC_OPTIONS:
      - --aout=alsa
    ```

---

### `CONTINUOUS_PLAYING`

Set to `true` to keep playing once the queue has been played: when the last
queued track starts playing, tracks inspired from it (its Deezer radio) are
added to the queue. Artist and title pairs that are already in the queue are
ignored.

Default: `false`

---

### `CONTINUOUS_PLAYING_BATCH_SIZE`

Maximal number of tracks added at once to the queue when `CONTINUOUS_PLAYING`
is active.

Default: `5`

---

### `CONNECTION_POOL_MAXSIZE`

Sets up the HTTP requests connection pool maximal size, _i.e._ the maximal number
of concurrent requests (and threads) used to fetch track information.
Increasing this value will speed up response time when querying a lot of track
information for a huge playlist, tracks search or favorite tracks.

Default: `10`

!!! Warning

    Set this configuration to a reasonable value: not higher than 30. Deezer
    will rate-limit you anyway.

---

### `ALWAYS_FETCH_RELEASE_DATE`

When listing track details, by default track lists don't show track release dates
(except for album tracks). If you want to always have this information, you can
set this configuration to `true`. By doing so, you will systematically fetch
track details from Deezer. You should know that this can slow down the CLI
reactivity.

Default: `false`

---

### `FAVORITE_SONGS_PAGINATE_BY`

Favorite tracks (see the `my tracks` command) are fetched page by page: this
setting defines the number of tracks per page. Track details of a page are
fetched in parallel (see `CONNECTION_POOL_MAXSIZE`).

Default: `10000`

---

### `DEBUG`

Set to `true` to enable debugging mode, CLI messages and server logs will be
more explicit.

Default: `false`

!!! Warning

    We strongly recommend to keep default `false` value when running Onzr outside of development.

---

### `SCHEMA`

The server URL schema.

Default: `http`

---

### `HOST`

This is the host the socket will be bound to. It can be an IPv4 or IPv6 address, or a
fully qualified domain name (_e.g._ `onzr.example.org`). Set this to `0.0.0.0`
if you want your application to be available from your local network.

Default: `localhost`

---

### `PORT`

This is the port the socket will be bound to.

Default: `9473`

---

### `API_ROOT_URL`

This is the root URL Onzr server will respond from.

Default: `/api/v1`

---

### `TRACK_STREAM_ENDPOINT`

The URL pattern used for the track stream endpoint.

!!! Tip

    The `rank` variable is supposed to be injected in the template.

Default: `/queue/{rank}/stream`

---

### `DEEZER_BLOWFISH_SECRET`

This secret is used to decrypt Deezer track stream on the fly.

!!! Danger

    This secret is distributed with Onzr and is **not** supposed to be changed.
    You won't be able to stream your music if this value is falsy.

---

### `THEME`

Onzr CLI uses colors defined in this theme.

Default:

```yaml
THEME:
  # Base palette
  primary_color: "#9B6BDF"
  secondary_color: "#75D7EC"
  tertiary_color: "#E356A7"
  # Entities
  title_color: "#9B6BDF"
  artist_color: "#75D7EC"
  album_color: "#E356A7"
  # Messages
  alert_color: "red"
```

Colors should be given as hexadecimal codes or names (_e.g._ `red`).

---

### `CLI_TABLE_RENDERING_STATUS_MIN_ROWS`

Rendering large tables (_e.g._ thousands of favorite tracks) may take a few
seconds: for tables with at least this number of rows, a "Rendering table…"
status is displayed while rendering (unless the `--quiet` flag is used).

Default: `1000`
