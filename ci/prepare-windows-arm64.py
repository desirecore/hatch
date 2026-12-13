"""Prepare a relocatable, preseeded Windows ARM64 Hatch runtime."""
import base64
import csv
import hashlib
import importlib.metadata
import sys
import zipfile
from pathlib import Path

module = "hatch/python/resolve.py"
hatch = importlib.metadata.distribution("hatch")
resolver = Path(hatch.locate_file(module))
old = resolver.read_bytes()
windows = b'    if sys.platform == "win32":\n        system = "windows"\n        abi = "msvc"\n'
if hatch.version != "1.16.5" or old.count(windows) != 1:
    raise SystemExit("Unrecognized Hatch Windows Python resolver")
new = old.replace(windows, windows + b'        if arch == "arm64":\n            arch = "aarch64"\n')

def wheel_digest(data):
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")

scripts = Path(sys.executable).resolve().parent / "Scripts"
removed = set()
for dist in importlib.metadata.distributions():
    records = [name for name in (dist.files or ()) if str(name).endswith(".dist-info/RECORD")]
    if len(records) != 1:
        continue
    record = Path(dist.locate_file(records[0]))
    with record.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    generated = {ep.name.casefold() for ep in dist.entry_points if ep.group in {"console_scripts", "gui_scripts"}}
    if dist.metadata["Name"].lower() == "pip":
        generated.update(("pip", "pip3", "pip3.13"))
    kept = []
    for row in rows:
        rel = row[0]
        path = Path(dist.locate_file(rel)).resolve()
        if dist.metadata["Name"].lower() == "hatch" and rel == module:
            if row[1:] != [wheel_digest(old), str(len(old))]:
                raise SystemExit("Installed Hatch resolver differs from its wheel metadata")
            resolver.write_bytes(new)
            row[1:] = [wheel_digest(new), str(len(new))]
        if (path.parent == scripts and path.suffix.lower() == ".exe"
                and path.stem.lower() in generated and path.stem.lower() not in {"uv", "uvx"}):
            if path.exists():
                with zipfile.ZipFile(path) as z:
                    if z.namelist() != ["__main__.py"]:
                        raise SystemExit(f"Unexpected launcher: {path.name}")
                path.unlink()
                removed.add(path.name.lower())
        else:
            kept.append(row)
    with record.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(kept)
if "hatch.exe" not in removed or {p.name.lower() for p in scripts.glob("*.exe")} != {"uv.exe", "uvx.exe", "uvw.exe"}:
    raise SystemExit("Unexpected bootstrap launcher inventory")

# This launcher may run only with a preseeded distribution. Packaging consumers
# must supply and verify the separate bootstrap archive before launching Hatch.
p = Path("pyapp/src/distribution.rs")
body = p.read_bytes()
anchor = b"pub fn materialize() -> Result<()> {\n"
if body.count(anchor) != 1:
    raise SystemExit("Unrecognized PyApp distribution implementation")
start = body.index(anchor) + len(anchor)
end = body.index(b"\n}\n", start)
if b"network::download(&distribution_source" not in body[start:end]:
    raise SystemExit("Unrecognized PyApp materialization code")
p.write_bytes(body[:start] + b'    bail!("Hatch requires its preseeded Python distribution")' + body[end:])
