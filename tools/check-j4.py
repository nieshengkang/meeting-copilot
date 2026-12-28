"""Inspect offline candidate and restored v8 artifacts without starting any app."""

import sys
from pathlib import Path

MARKS = [b"X-MC-J4-Capability", b"decision-memory/", b"dm_versions", b"decisionMemory", b"--j4-candidate"]


def inspect(root):
    for tree in ("c431167", "223bb65"):
        archive = root / tree
        count = 0
        for folder in ("frontend/dist", "frontend/dist-electron", "backend/app"):
            files = [p for p in (archive / folder).rglob("*") if p.suffix in {".js", ".map", ".py", ".html"}]
            assert files, folder
            for p in files:
                body = p.read_bytes()
                assert not any(m in body for m in MARKS), p
            count += len(files)
        assert (archive / "frontend/dist-electron/main.js").exists()
        assert (archive / "frontend/dist-electron/preload.js").exists()
        print(tree, count, "files clean")
    out = root / "candidate"
    main = (out / "dist-electron/main.js").read_bytes()
    assert b"X-MC-J4-Capability" in main and b"--j4-candidate" in main
    assert b"copilotBridge.decisionMemory" in (out / "dist-electron/preload.js").read_bytes()
    assert list((out / "dist/assets").glob("MemoryPanel-*.js"))
    for file in out.rglob("*.js"):
        if file.name != "main.js":
            data = file.read_bytes()
            assert b"X-MC-J4-Capability" not in data and b"J4/1 " not in data, file
    assert not list(out.rglob("*.map"))
    legacy = list((root / "renderer").rglob("*.js"))
    assert legacy
    for p in legacy:
        assert not any(m in p.read_bytes() for m in MARKS), p
    inspect_release(Path("frontend"))
    print("candidate renderer and capability boundary OK")


def inspect_release(root):
    renderer, desktop = root / "dist", root / "dist-electron"
    assert list((renderer / "assets").glob("ReviewWorkspace-*.js"))
    assert list((renderer / "assets").glob("MemoryPanel-*.js"))
    for p in [*renderer.rglob("*.js"), *desktop.glob("*[pP]reload.js")]:
        body = p.read_bytes()
        # The granted bridge is visible, the protocol and process grant never are.
        for mark in (b"X-MC-J4-Capability", b"J4/1 ", b"decision-memory/", b"dm_versions",
                     b"--j4-candidate", b"--j4-official", b"--j4-rollback"):
            assert mark not in body, (p, mark)
    assert b"copilotBridge.decisionMemory" in (desktop / "decisionMemoryPreload.js").read_bytes()
    assert b"X-MC-J4-Capability" in (desktop / "decisionMemoryWire.js").read_bytes()
    assert (desktop / "decisionMemoryDialog.html").is_file()
    print("desktop renderer and capability boundary OK")


if __name__ == "__main__":
    if sys.argv[1:] == ["--release"]:
        inspect_release(Path("frontend"))
    else:
        inspect(Path(sys.argv[1]))
