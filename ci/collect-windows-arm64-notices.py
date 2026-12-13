"""Keep the native launcher attribution with its required bootstrap archive."""
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import sys
from pathlib import Path

metadata = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
root = Path(sys.prefix)
notices = root / "DesireCore-third-party"
notices.mkdir(exist_ok=False)
lock = Path("pyapp/Cargo.lock")
shutil.copy2(lock, notices / "PyApp-Cargo.lock")
shutil.copy2("LICENSE.txt", notices / "Hatch-LICENSE.txt")
apache = Path("ci/pyapp-APACHE-2.0.txt").read_bytes().replace(b"\r\n", b"\n")
if hashlib.sha256(apache).hexdigest() != "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30":
    raise SystemExit("Unexpected Apache-2.0 text")
(notices / "PyApp-APACHE-2.0.txt").write_bytes(apache)
names = re.compile(r"^(LICENSE|LICENCE|COPYING|COPYRIGHT|NOTICE|UNLICENSE)([-_. ]|$)", re.I)
packages = {p["id"]: p for p in metadata["packages"]}
nodes = {n["id"]: n for n in metadata["resolve"]["nodes"]}
pyapp = metadata["resolve"]["root"]
if packages[pyapp]["name"] != "pyapp" or packages[pyapp]["version"] != "0.22.0":
    raise SystemExit("Unexpected PyApp root")
# Retain build dependencies too; the inventory is intentionally not a
# statement that every recorded crate was linked into the launcher.
seen, queue = set(), [pyapp]
while queue:
    package_id = queue.pop()
    if package_id in seen:
        continue
    seen.add(package_id)
    for dep in nodes[package_id]["deps"]:
        if any(kind["kind"] != "dev" for kind in dep["dep_kinds"]):
            queue.append(dep["pkg"])

pinned_dir = Path(__file__).resolve().parent / "cargo-notices"
pinned = json.loads((pinned_dir / "sources.json").read_text(encoding="utf-8"))
rust = []
missing = []
for package_id in sorted(seen - {pyapp}):
    p = packages[package_id]
    if not str(p.get("source", "")).startswith("registry+https://github.com/rust-lang/crates.io-index"):
        raise SystemExit(f"Unrecognized crate source: {p['id']}")
    source = Path(p["manifest_path"]).parent
    files = {f for f in source.rglob("*") if f.is_file() and
             (names.match(f.name) or any(part.casefold() in {"licenses", "licences", "notices"}
                                         for part in f.relative_to(source).parts[:-1]))}
    if p["license_file"]:
        files.add(source / p["license_file"])
    key = f"{p['name']}@{p['version']}"
    output = notices / "rust" / f"{p['name']}-{p['version']}"
    upstream = None
    if not files:
        upstream = pinned.get(key)
        if not upstream:
            missing.append(f"Cargo: {key}")
            continue
        vcs = json.loads((source / ".cargo_vcs_info.json").read_text(encoding="utf-8"))
        if vcs["git"]["sha1"] != upstream["revision"]:
            raise SystemExit(f"Crate source revision does not match notice: {key}")
        raw = (pinned_dir / (key + ".txt")).read_bytes().replace(b"\r\n", b"\n")
        blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        if blob != upstream["blob"]:
            raise SystemExit(f"Notice source blob does not match: {key}")
        output.mkdir(parents=True)
        (output / "LICENSE").write_bytes(raw)
    for path in sorted(files):
        dest = output / path.resolve().relative_to(source.resolve())
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    rust.append({"name": p["name"], "version": p["version"], "license": p["license"],
                 "upstreamNotice": upstream,
                 "notices": [f.relative_to(notices).as_posix() for f in sorted(output.rglob("*")) if f.is_file()]})


python = []
for d in sorted(importlib.metadata.distributions(), key=lambda d: d.metadata["Name"].casefold()):
    license_paths = [Path(d.locate_file(f)) for f in d.files or ()
                     if ".dist-info/" in str(f) and ("/licenses/" in str(f) or names.match(f.name))]
    files = [f.resolve().relative_to(root.resolve()).as_posix() for f in license_paths if f.is_file()]
    if not files:
        missing.append(f"Python: {d.metadata['Name']}=={d.version}")
        continue
    python.append({"name": d.metadata["Name"], "version": d.version, "notices": sorted(files)})
if not (root / "LICENSE.txt").is_file():
    missing.append("CPython: LICENSE.txt")
if missing:
    raise SystemExit("Missing notice evidence: " + ", ".join(missing))
record = {
    "forkCommit": os.environ["GITHUB_SHA"],
    "hatchUpstream": "b998d2b755bc0dca20054f96da8981532444fc2a",
    "hatchVersion": "1.16.5",
    "pyappRevision": os.environ["PYAPP_REVISION"],
    "pyappLicenseChoice": "Apache-2.0 (upstream Cargo.toml: Apache-2.0 OR MIT)",
    "modifications": ["Hatch resolver maps Windows arm64 to aarch64",
                      "PyApp requires the preseeded runtime instead of downloading its bootstrap"],
    "cpythonSourceSha256": os.environ["ARCHIVE_SHA256"],
    "rustToolchain": os.environ["RUST_TOOLCHAIN"],
    "cargoLockSha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
    "rustNoticeScope": "Non-dev locked target dependency graph, including build-time crates; not a link map.",
    "rust": rust,
    "python": python,
}
(notices / "NOTICE.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
print(f"ARM64 notice inventory: {len(rust)} Cargo packages, {len(python)} Python packages")
