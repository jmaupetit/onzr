## Install dependencies

Contributing to Onzr requires the following dependencies to be installed:

- [GNU Make](https://www.gnu.org/software/make/)
- [`uv`](https://docs.astral.sh/uv/)
- [VLC](https://www.videolan.org/vlc/)
- [VHS](https://github.com/charmbracelet/vhs)

!!! Note

    Depending on your operating system, use your favorite package manager
    (`brew`, `apt`, `pacman`, ...) to install them!

### Using Nix

If you use [Nix](https://nixos.org) (with flakes enabled), the project's flake
provides a development shell with all required dependencies (Python, `uv`, VLC
and GNU Make):

```sh
nix develop

# or, to also get VHS (required to generate documentation GIFs)
nix develop .#docs
```

Entering the shell syncs the project's virtual environment (`uv sync`) and
exposes VLC libraries to `python-vlc`. With [direnv](https://direnv.net),
run `direnv allow` once to enter it automatically.

!!! Note

    If a virtual environment was previously created with a uv-managed Python,
    remove it first (`rm -rf .venv`).

To install your development version of Onzr system-wide (instead of
`uv tool install .`):

```sh
# Try it without installing it
nix run .

# Install it in your user profile
nix profile install .

# Upgrade it after changes
nix profile upgrade onzr
```

!!! Note

    Nix flakes only see files tracked by git: `git add` new files before
    building the package.

## Bootstrap the project

To quickly start contributing to this project, we've got you covered! Once
you've forked/cloned the project, use GNU Make to ease your life:

```sh
# Clone the forked project somewhere on your system
git clone git@github.com:my_username/onzr.git

# Enter the project's root directory
cd onzr

# Prepare your working environment
make bootstrap
```

You can now start the development server:

```sh
make run
```

Test Onzr development server in a new terminal as the server is still running
in the previous one:

```sh
uv run onzr artist 1 --top --ids | \
  uv run onzr add - && \
  uv run onzr play
```

!!! Question "Musical quiz"

    Enjoying what you hear? What is the artist who was given the ID `1`?

## Quality checks

You can run tests and linters using dedicated GNU Make rules:

```sh
# Run the tests suite
make test

# Linters!
make lint
```

!!! tip

    💡 Don't be surprised to hear strange noises during tests execution 😅

Happy hacking 😻
