#!/usr/bin/env python3
"""One-time build of the corporate SDK on a Mac or Linux Android build host."""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from verify import (ABIS, BASE, ENGINE, NATIVE, TAG, check_sdk,
                    check_source, git, inventory, jar_name, require, verify_archive)

PARENT = "f205e169e9de4e177e6f6179e72ad1992de55d25"
BRANCH = "grand-3.44.0"
DART = "98116461144f4429ab873f8497023a5ec3b08127"
SDK = Path(__file__).resolve().parents[1]
WORK = SDK.parent
TOOLS = WORK / "depot_tools"


def run(*cmd, cwd=SDK):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, check=True, cwd=cwd)


def source_revision():
    require(git(SDK, "rev-parse", "HEAD^") == PARENT and git(SDK, "rev-parse", "HEAD~2") == BASE,
            "clone grand-3.44.0-src with --depth=3 or full history")
    require(not git(SDK, "diff", "--name-only", "HEAD"), "dirty SDK checkout")
    check_source(SDK)
    return git(SDK, "rev-parse", "HEAD")


def dependencies():
    if not shutil.which("gclient"):
        if not TOOLS.exists():
            run("git", "clone", "--depth=1",
                "https://chromium.googlesource.com/chromium/tools/depot_tools.git", TOOLS, cwd=WORK)
        os.environ["PATH"] = str(TOOLS) + os.pathsep + os.environ["PATH"]
    standard = (SDK / "engine/scripts/standard.gclient").read_bytes().replace(
        b"https://github.com/flutter/flutter.git", b"https://github.com/Dynamic-Technologies-TOO/flutter.git")
    config = SDK / ".gclient"
    if not config.exists():
        config.write_bytes(standard)
    require(config.read_bytes() == standard, "unexpected .gclient")
    before = git(SDK, "rev-parse", "HEAD")
    run("gclient", "sync", "--no-history")
    require(before == git(SDK, "rev-parse", "HEAD"), "gclient moved the SDK checkout")
    require(git(SDK / "engine/src/flutter/third_party/dart", "rev-parse", "HEAD") == DART,
            "Dart revision must match the official gen_snapshot")
    check_source(SDK)


def build(jobs, source):
    src = SDK / "engine/src"
    dest = SDK / NATIVE
    dest.mkdir(parents=True, exist_ok=True)
    for abi, (cpu, _, _) in ABIS.items():
        name = "grand_release_" + cpu
        out = src / "out" / name
        # AGP must extract the symbol table for the AAB. Keep line tables and let AGP strip the .so.
        run("./flutter/tools/gn", "--android", "--android-cpu", cpu, "--runtime-mode", "release",
            "--no-stripped", "--gn-args=symbol_level=1", "--no-rbe", "--no-goma",
            "--target-dir", name, cwd=src)
        run(SDK / "third_party/ninja/ninja", "-C", out, "-j", str(jobs),
            "flutter/shell/platform/android:android_jar", cwd=src)
        jar = out / jar_name(abi)
        require(jar.stat().st_size < 100 * 1024 * 1024, f"{jar.name} exceeds GitHub's file limit")
        shutil.copyfile(jar, dest / jar_name(abi))
        print("Keep unstripped symbols:", out / "libflutter.so")
    check_source(SDK)
    require(not git(SDK, "diff", "--name-only", "HEAD"), "tracked sources changed during build")
    info = inventory(SDK, source)
    (dest / "release.json").write_text(json.dumps(info, sort_keys=True, indent=2) + "\n")
    # Keep the build checkout intact. The release is a sibling of the source commit.
    with tempfile.TemporaryDirectory(dir=WORK) as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))
        def index(*args):
            return subprocess.check_output(["git", *args], cwd=SDK, env=env, text=True).strip()
        index("read-tree", source)
        index("add", "-f", "--", NATIVE / "release.json", *(NATIVE / jar_name(a) for a in ABIS))
        tree = index("write-tree")
        release = index("commit-tree", tree, "-p", PARENT, "-m",
                        f"Bundle verified Android ARM release engines and SDK integration for {TAG}")
    run("git", "tag", TAG, release)


def validate(source):
    # Use a fresh shallow clone. No gclient checkout or maintainer cache is available to Gradle.
    require(git(SDK, "rev-parse", TAG + "^") == PARENT, "unexpected tag parent")
    changed = git(SDK, "diff", "--name-only", source, TAG).splitlines()
    files = [NATIVE / "release.json"] + [NATIVE / jar_name(a) for a in ABIS]
    require(set(changed) == {str(p) for p in files}, "unexpected SDK release diff")
    with tempfile.TemporaryDirectory(dir=WORK) as directory:
        clean = Path(directory) / "sdk"
        sample = Path(directory) / "sdk_check"
        run("git", "clone", "--depth=1", "--branch", TAG, SDK.as_uri(), clean)
        manifest = check_sdk(clean, source)
        flutter = clean / "bin/flutter"
        os.environ["PATH"] = str(clean / "bin") + os.pathsep + os.environ["PATH"]
        os.environ["FLUTTER_ROOT"] = str(clean)
        os.environ["FLUTTER_SUPPRESS_ANALYTICS"] = "true"
        run(flutter, "--no-version-check", "--version", cwd=clean)
        version = json.loads((clean / "bin/cache/flutter.version.json").read_text())
        require(version["frameworkVersion"] == "3.44.0" and
                version["frameworkRevision"] == git(clean, "rev-parse", "HEAD") and
                (clean / "bin/cache/engine.stamp").read_text().strip() == ENGINE,
                "unexpected Flutter version or engine stamp")
        run(flutter, "create", "--empty", "--platforms=android", "--no-pub", sample, cwd=clean)
        for kind, output in [("apk", "flutter-apk/app-release.apk"),
                             ("appbundle", "bundle/release/app-release.aab")]:
            run(flutter, "build", kind, "--release", "--target-platform=android-arm,android-arm64",
                cwd=sample)
            verify_archive(sample / "build/app/outputs" / output, manifest)
    print("Validated", TAG, git(SDK, "rev-parse", TAG))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--publish", action="store_true", help="push validated branch and tag over SSH")
    args = parser.parse_args()
    require(args.jobs > 0 and sys.platform in ("linux", "darwin"), "use macOS or Linux and positive --jobs")
    require(" " not in str(SDK), "use a dedicated checkout in a path without spaces")
    source = source_revision()
    if not git(SDK, "tag", "--list", TAG):
        if sys.platform == "darwin":
            run("xcodebuild", "-version", cwd=WORK)
            if platform.machine() == "arm64":
                run("/usr/bin/arch", "-x86_64", "/usr/bin/true", cwd=WORK)
        dependencies()
        build(args.jobs, source)
    validate(source)
    if args.publish:
        run("git", "push", "--atomic", "git@github.com:Dynamic-Technologies-TOO/flutter.git",
            f"refs/tags/{TAG}:refs/heads/{BRANCH}", f"refs/tags/{TAG}:refs/tags/{TAG}")
    else:
        print("Local SDK only. Add --publish to upload this verified release.")


if __name__ == "__main__":
    main()
