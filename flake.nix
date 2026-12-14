{
  description = "The one-hour-late Deezer CLI.";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.uv2nix.follows = "uv2nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      pyproject-nix,
      uv2nix,
      pyproject-build-systems,
      ...
    }:
    let
      inherit (nixpkgs) lib;

      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      pyproject = lib.importTOML ./pyproject.toml;

      # Python dependencies are resolved from uv.lock
      workspace = uv2nix.lib.workspace.loadWorkspace { workspaceRoot = ./.; };
      overlay = workspace.mkPyprojectOverlay { sourcePreference = "wheel"; };

      pythonFor = pkgs: pkgs.python313;

      pythonSetFor =
        pkgs:
        (pkgs.callPackage pyproject-nix.build.packages { python = pythonFor pkgs; }).overrideScope (
          lib.composeManyExtensions [
            pyproject-build-systems.overlays.default
            overlay
          ]
        );

      # python-vlc loads libvlc at runtime (ctypes): tell it where to find it
      vlcEnv = pkgs: {
        PYTHON_VLC_LIB_PATH = "${pkgs.vlc}/lib/libvlc.so";
        PYTHON_VLC_MODULE_PATH = "${pkgs.vlc}/lib/vlc/plugins";
      };
    in
    {
      packages = forAllSystems (
        pkgs:
        let
          venv = (pythonSetFor pkgs).mkVirtualEnv "onzr-env" workspace.deps.default;
          env = vlcEnv pkgs;
        in
        {
          default = self.packages.${pkgs.stdenv.hostPlatform.system}.onzr;
          onzr =
            pkgs.runCommand "onzr-${pyproject.project.version}"
              {
                nativeBuildInputs = [ pkgs.makeWrapper ];
                meta = {
                  inherit (pyproject.project) description;
                  homepage = pyproject.project.urls.Repository;
                  license = lib.licenses.mit;
                  mainProgram = "onzr";
                };
              }
              ''
                mkdir -p $out/bin
                makeWrapper ${venv}/bin/onzr $out/bin/onzr \
                  --set-default PYTHON_VLC_LIB_PATH ${env.PYTHON_VLC_LIB_PATH} \
                  --set-default PYTHON_VLC_MODULE_PATH ${env.PYTHON_VLC_MODULE_PATH}
              '';
        }
      );

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = lib.getExe self.packages.${pkgs.stdenv.hostPlatform.system}.onzr;
        };
      });

      devShells = forAllSystems (
        pkgs:
        let
          python = pythonFor pkgs;
        in
        rec {
          default = pkgs.mkShell (
            {
              packages = [
                python
                pkgs.uv
                pkgs.gnumake
              ];

              # Use the Nix interpreter, never let uv download its own
              UV_PYTHON = "${python}/bin/python";
              UV_PYTHON_DOWNLOADS = "never";

              # Libraries required by prebuilt (manylinux) wheels
              LD_LIBRARY_PATH = lib.makeLibraryPath [
                pkgs.stdenv.cc.cc.lib
                pkgs.zlib
              ];

              shellHook = ''
                unset PYTHONPATH
                uv sync --locked --all-extras --dev
                export PATH="$(git rev-parse --show-toplevel)/.venv/bin:$PATH"
              '';
            }
            // vlcEnv pkgs
          );

          # Heavy (pulls chromium): only required to record documentation GIFs
          docs = default.overrideAttrs (old: {
            nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.vhs ];
          });
        }
      );

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
