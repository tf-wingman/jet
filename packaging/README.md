# Native packages

Build from a clean, committed checkout on the target operating system:

```sh
scripts/build-package --output /absolute/path/to/packages
```

Use the repository's Node.js version, stable Rust, uv and Python 3.14 or
later to run the builder. On macOS, install Xcode Command Line Tools and
put the rustup-managed Cargo and Rust executables on `PATH`. On Arch Linux,
install `base-devel`, GTK 4, libadwaita and WebKitGTK 6.0 development files.
The macOS icon build also needs `rsvg-convert` from librsvg and Apple's
`iconutil`; install librsvg with `brew install librsvg` if needed.
The builder uses uv's managed, relocatable Python 3.14 distribution and the
dependencies in `service/uv.lock`. Python and the dependencies ship inside
the package, alongside the compiled web app; installation needs no language
toolchain or package downloads. Build dependencies still need network access.

The package filename and bundled `lib/jet/build.json` record the source revision.
Every build checks the relocated Python runtime, service API, web login and
static assets against an isolated temporary profile. Each artifact has a
SHA-256 checksum file.

The application, Dock/taskbar and favicon artwork comes from
`assets/logo/ios/AppIcon.svg`. The macOS builder renders the icon at every
required ICNS resolution. Linux embeds the icon and installs it in the
hicolor icon theme. In-app branding uses `assets/logo/pilot-cockpit.svg`,
clipped to its circular boundary in the web interface and GTK sidebar.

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

The `.dmg` contains a self-contained `Jet.app` for the build host's architecture.
Open the disk image, drag `Jet.app` to Applications, then open the copied app.
Jet starts its bundled service and opens the web interface in your default browser.
It reuses a running service for your profile when one is available.

The app contains Python, its locked dependencies, the CLI, relay and web assets.
It needs no administrator password and registers no login service. The service
starts when the app or bundled CLI needs it and stays available for other clients.
Configuration and state remain in their existing per-user directories. App-started
service logs are written to `~/.local/state/jet/desktop-service.log` by default.

For the terminal client and service commands, use the copies inside the app:

```sh
/Applications/Jet.app/Contents/Resources/bin/jet
/Applications/Jet.app/Contents/Resources/bin/jet-service login-url
```

The app can be moved to another directory; its commands locate their runtime
relative to the bundle. The native GTK desktop client requires Linux.

The builder signs the app and bundled native libraries with ad hoc signatures.
The build is not notarized; distribution with Developer ID signing requires a
separate signing identity. Python runs with bytecode writes disabled so opening
the app preserves its signature and works from a read-only disk image.
