"""Stage the standard receiver UF2 or mirror the tested release bytes."""

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path


def version_number(version):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("expected an unprefixed major.minor.patch version")
    # The WebUSB build field is 12 bytes. Truncation breaks reboot verification.
    if len(version) > 12:
        raise ValueError("version does not fit the receiver's build field")
    return tuple(map(int, version.split(".")))


def verify_image(data, version, commit):
    version_number(version)
    if not re.fullmatch("[a-f0-9]{8,40}", commit):
        raise ValueError("expected the source commit's short hash")
    count, partial = divmod(len(data), 512)
    # Preserve the RF journal at 0x86000 and all storage above it.
    if partial or not count or 0x26000 + count * 256 > 0x86000:
        raise ValueError("invalid UF2 size for the OpenPuck application region")
    image = bytearray()
    for i in range(count):
        off = i * 512
        expected = (0x0A324655, 0x9E5D5157, 0x2000, 0x26000 + i * 256,
                    256, i, count, 0xADA52840)
        if (struct.unpack_from("<8I", data, off) != expected or
                struct.unpack_from("<I", data, off + 508)[0] != 0x0AB16F30):
            raise ValueError(f"invalid nRF52840 application block {i}")
        image.extend(data[off + 32:off + 288])
    for marker in (version, commit, "OPK-FWUP-v1"):
        if not re.search(rb"(?<![0-9a-zA-Z.])" + re.escape(marker.encode("ascii")) + b"\0", image):
            raise ValueError(f"missing build marker {marker}")


def stage(version, commit, source, destination):
    data = source.read_bytes()
    verify_image(data, version, commit)
    name = f"OpenPuck-{version}-standard.uf2"
    checksum = f"{hashlib.sha256(data).hexdigest()}  {name}\n"
    destination.mkdir()
    (destination / name).write_bytes(data)
    (destination / "SHA256SUMS.txt").write_text(checksum)
    print(checksum, end="")


def mirror(version, commit, source, destination):
    version_number(version)
    name = f"OpenPuck-{version}-standard.uf2"
    data = (source / name).read_bytes()
    checksum = f"{hashlib.sha256(data).hexdigest()}  {name}\n"
    if (source / "SHA256SUMS.txt").read_text() != checksum:
        raise ValueError("release checksum or filename mismatch")
    verify_image(data, version, commit)

    out = destination / name
    manifest = destination / "manifest.json"
    if out.is_symlink() or manifest.is_symlink():
        raise ValueError("unexpected symlink on firmware branch")
    entries = json.loads(manifest.read_text()) if manifest.exists() else {}
    if out.exists() and out.read_bytes() != data:
        raise ValueError(f"refusing to replace {name}")
    entries[name] = {"panelUpdate": True}
    if not out.exists():
        out.write_bytes(data)
    manifest.write_text(json.dumps(entries, indent=1, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-version")
    check.add_argument("version")
    check.add_argument("published", nargs="*")
    for operation in (stage, mirror):
        cmd = commands.add_parser(operation.__name__)
        cmd.add_argument("version")
        cmd.add_argument("commit")
        cmd.add_argument("source", type=Path)
        cmd.add_argument("destination", type=Path)
        cmd.set_defaults(operation=operation)
    args = parser.parse_args()
    if args.command == "check-version":
        new = version_number(args.version)
        if any(new <= version_number(v) for v in args.published):
            parser.error("version must be newer than existing tags")
    else:
        args.operation(args.version, args.commit, args.source, args.destination)


if __name__ == "__main__":
    main()
