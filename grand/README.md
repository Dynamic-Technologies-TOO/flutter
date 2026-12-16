# Flutter 3.44.0 with the Android PowerVR backport

The base is Flutter 3.44.0 (`559ffa3f75e7`). The first commit applies
[flutter/flutter#191808](https://github.com/flutter/flutter/pull/191808).
On PowerVR B-series GPUs, Impeller falls back to OpenGL ES. The second
commit wires the ARM release JARs into Gradle. The embedding, Dart SDK,
gen_snapshot, debug, profile, x64 and iOS keep their upstream artifacts.
The Flutter framework reports 3.44.0 on the corporate release tag.

## Use the published SDK

Wait for the tag below. A branch checkout is for maintainers only.

```sh
git clone --depth 1 --branch grand-3.44.0-pvr.1 \
  https://github.com/Dynamic-Technologies-TOO/flutter.git "$HOME/flutter-grand"
export PATH="$HOME/flutter-grand/bin:$PATH"
flutter --version
flutter precache --android
```

Set the same path in the IDE. Avoid `flutter upgrade` on this pinned checkout.
Use a new versioned tag for subsequent releases. The tracked files in
`grand/android` include both native JARs and their SHA-256 and GNU build IDs.

## Build and publish once

Use a dedicated working directory on macOS or Linux, Git with a configured
identity, Python 3.9+, curl, unzip and an Android build environment with
JDK 17, Android SDK command-line tools and accepted Android SDK licenses.
For [engine prerequisites](../docs/engine/contributing/Setting-up-the-Engine-development-environment.md)
install Xcode and Rosetta on Apple Silicon or pkg-config on Linux.
The build downloads depot_tools if gclient is missing and uses Ninja from DEPS.
Allow substantial free disk space for engine dependencies and two LTO builds.
Use an account with SSH push access to this fork for publication.

```sh
git clone --depth 3 --branch grand-3.44.0-src \
  https://github.com/Dynamic-Technologies-TOO/flutter.git "$HOME/grand-engine/flutter"
cd "$HOME/grand-engine/flutter"
python3 grand/release.py --publish
```

Omit `--publish` to build and validate locally. Use `--jobs 2` on a memory-constrained
machine. The script builds both ABIs, records a local tag and builds a sample APK
and AAB in a fresh shallow clone. Only after both archives pass the engine ID
checks does it push the release branch and tag atomically. A failed validation
can be retried from the same checkout without recompiling the engine.
Preserve the original libflutter.so files from engine/src/out/grand_release_*
for symbolication.

The source and release commits share the backport as their parent.
The release tree adds exactly the two JARs and release.json to the source tree.
The source branch stays available to reproduce the build.
The SDK source tree contains no application code or signing credentials.
