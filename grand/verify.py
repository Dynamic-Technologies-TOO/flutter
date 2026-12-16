#!/usr/bin/env python3
"""Check the corporate Android release toolchain and its native binaries."""
import hashlib
import json
import os
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

TAG = "grand-3.44.0-pvr.1"
BASE = "559ffa3f75e7402d65a8def9c28389a9b2e6fe42"
ENGINE = "4c525dac5ebe5971c5708ef73558ed8edcf4a362"
FIX = "8151540462a4640265aad4881487330f73fbe9c6"
ABIS = {"armeabi-v7a": ("arm", 1, 40), "arm64-v8a": ("arm64", 2, 183)}
NATIVE = Path("grand/android")
DRIVER = Path("engine/src/flutter/impeller/renderer/backend/vulkan")
SOURCES = {
    DRIVER / "driver_info_vk.cc": "7d8d59c07e4550f42d527a31b5e130b525f2aed7b8b6573e76c831c29ad9a72e",
    DRIVER / "driver_info_vk_unittests.cc": "3f9a8a90697a81f37890a3ec4758bd662be0c5a050d28dc1bd1491c937e04cc1",
}


def require(condition, message):
    if not condition:
        raise SystemExit(f"Grand Flutter ({TAG}): {message}")


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check_source(root):
    require((root / "bin/internal/engine.version").read_text().strip() == ENGINE,
            "wrong engine.version")
    for path, sha in SOURCES.items():
        require(digest(root / path) == sha, f"missing upstream fix in {path}")


def jar_name(abi):
    return abi.replace("-", "_") + "_release.jar"


def elf_id(data, abi):
    # GNU build ID survives Android's debug-symbol stripping.
    _, cls, machine = ABIS[abi]
    require(data[:6] == b"\x7fELF" + bytes([cls, 1]) and
            struct.unpack_from("<HH", data, 16) == (3, machine), "wrong ELF for " + abi)
    if cls == 2:
        off = struct.unpack_from("<Q", data, 32)[0]
        size, count = struct.unpack_from("<HH", data, 54)
    else:
        off = struct.unpack_from("<I", data, 28)[0]
        size, count = struct.unpack_from("<HH", data, 42)
    for i in range(count):
        header = off + i * size
        if struct.unpack_from("<I", data, header)[0] != 4:  # PT_NOTE
            continue
        if cls == 2:
            pos, length = struct.unpack_from("<Q16xQ", data, header + 8)
        else:
            pos, length = struct.unpack_from("<I8xI", data, header + 4)
        end = pos + length
        require(end <= len(data), "invalid ELF note segment")
        while pos + 12 <= end:
            n, d, kind = struct.unpack_from("<III", data, pos)
            pos += 12
            name = data[pos:pos+n]
            pos += (n + 3) & ~3
            if name == b"GNU\0" and kind == 3 and d and pos + d <= end:
                return data[pos:pos+d].hex()
            pos += (d + 3) & ~3
    raise SystemExit("No GNU build ID for " + abi)


def inventory(root, source):
    result = {"sdk": TAG, "source": source, "base": BASE, "engine": ENGINE, "fix": FIX, "abis": {}}
    for abi in ABIS:
        jar = root / NATIVE / jar_name(abi)
        key = f"lib/{abi}/libflutter.so"
        with zipfile.ZipFile(jar) as archive:
            require(archive.namelist() == [key], f"invalid native JAR {jar.name}")
            build_id = elf_id(archive.read(key), abi)
        result["abis"][abi] = {"sha256": digest(jar), "build_id": build_id}
    return result


def check_sdk(root, source):
    require((root / NATIVE / "release.json").is_file(),
            f"select the corporate SDK on PATH (found {root}). See grand/README.md")
    require(not os.environ.get("FLUTTER_PREBUILT_ENGINE_VERSION", "").strip() or
            os.environ["FLUTTER_PREBUILT_ENGINE_VERSION"] == ENGINE, "conflicting engine override")
    head = git(root, "rev-parse", "HEAD")
    require(TAG in git(root, "tag", "--points-at", "HEAD").splitlines(),
            f"wrong SDK commit {head} or missing tag")
    require(not git(root, "diff", "--name-only", "HEAD", "--", "bin", "grand",
                    "packages/flutter_tools", "packages/flutter", "engine/src/flutter/impeller"),
            "local SDK changes found")
    check_source(root)
    manifest = json.loads(git(root, "show", "HEAD:grand/android/release.json"))
    require(inventory(root, source) == manifest, "JAR hashes or release metadata differ from the SDK")
    print(f"Grand Flutter OK: {TAG} ({head[:12]})")
    return manifest


def verify_archive(path, manifest):
    prefix = "base/" if path.suffix == ".aab" else ""
    expected = {f"{prefix}lib/{abi}/libflutter.so": abi for abi in ABIS}
    with zipfile.ZipFile(path) as archive:
        libs = [p for p in archive.namelist() if p.endswith("/libflutter.so")]
        require(sorted(libs) == sorted(expected), f"unexpected engines in {path}: {libs}")
        for name, abi in expected.items():
            build_id = elf_id(archive.read(name), abi)
            require(build_id == manifest["abis"][abi]["build_id"], f"wrong engine for {abi}")
            print(f"Grand engine OK: {abi} {build_id}")


if __name__ == "__main__":
    require(len(sys.argv) in (2, 3), "usage: verify.py SOURCE_COMMIT [APK_OR_AAB]")
    sdk = Path(__file__).resolve().parents[1]
    release = check_sdk(sdk, sys.argv[1])
    if len(sys.argv) == 3:
        require((sdk / "bin/cache/engine.stamp").read_text().strip() == ENGINE,
                "unexpected engine.stamp after build")
        verify_archive(Path(sys.argv[2]), release)
