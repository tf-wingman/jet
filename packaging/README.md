# Native packages

Build from a clean, committed checkout on the target operating system:

```sh
scripts/build-package --output /absolute/path/to/packages
```

Use the repository's Node.js version, stable Rust, uv and Python 3.14 or
later to run the builder. On macOS, install Xcode Command Line Tools and
put the rustup-managed Cargo and Rust executables on `PATH`. On Arch Linux,
install `base-devel`, GTK 4, libadwaita and WebKitGTK 6.0 development files.
The builder uses uv's managed, relocatable Python 3.14 distribution and the
dependencies in `service/uv.lock`. Python and the dependencies ship inside
the package, alongside the compiled web app; installation needs no language
toolchain or package downloads. Build dependencies still need network access.

The package filename and `lib/jet/build.json` record the source revision.
Every build checks the relocated Python runtime, service API, web login and
static assets against an isolated temporary profile. Each artifact has a
SHA-256 checksum file.

## Arch Linux x86_64

The `.pkg.tar.zst` installs the CLI, GTK desktop app, service, relay and web
app. Its system dependencies are declared in the package metadata.

```sh
sudo pacman -U /path/to/jet-*.pkg.tar.zst
systemctl --user enable --now jet.service
jet-service login-url
```

Run `jet` for the terminal client or launch Jet from the applications menu.
The service unit is installed in `/usr/lib/systemd/user`; the bundled Python
runtime and web assets are in `/usr/lib/jet`.

If switching from `scripts/install-local`, the old unit under
`~/.config/systemd/user/jet.service` takes precedence. Stop the service,
back up and remove that unit, then run `systemctl --user daemon-reload`
before starting the packaged service. Old executables in `~/.local/bin`
may also precede the packaged executables in `/usr/bin` on your `PATH`.
Existing Jet configuration and state stay in their per-user directories.

## macOS

The `.pkg` installs the CLI, service, relay and web app for the build host's
architecture. Open the package with Installer, or use:

```sh
sudo installer -pkg /path/to/jet-*-macos-arm64.pkg -target /
```

Open `/Applications/Jet.app` to launch the web app in your default browser,
or run `/usr/local/bin/jet` in Terminal. The service starts for the logged-in
console user after installation and for other users at their next login.
Use `/usr/local/bin/jet-service login-url` to obtain a one-time web address.
The native GTK desktop client requires Linux.

Commands live in `/usr/local/bin`, the bundled Python runtime and web assets
in `/usr/local/lib/jet`, and the LaunchAgent in
`/Library/LaunchAgents/org.jet.service.plist`. The builder applies ad hoc
code signatures. The installer package is unsigned and is not notarized;
distribution with Developer ID signing requires a separate signing identity.
