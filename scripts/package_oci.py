"""Package the Twiggy Genie stack for Oracle Resource Manager."""

import argparse
import base64
import ipaddress
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def public_key(path: Path) -> bytes:
    if (
        path.suffix.lower() != ".pub"
        or not path.is_file()
        or path.stat().st_size > 8192
    ):
        raise ValueError("Supply a single SSH Ed25519 public key in a .pub file")
    lines = path.read_bytes().splitlines()
    fields = lines[0].split() if len(lines) == 1 else []
    if len(fields) < 2 or fields[0] != b"ssh-ed25519":
        raise ValueError("Expected one ssh-ed25519 public key")
    # OpenSSH encodes the algorithm name and key as two length-prefixed strings.
    prefix = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
    blob = base64.b64decode(fields[1], validate=True)
    if not blob.startswith(prefix) or len(blob) != len(prefix) + 32:
        raise ValueError("Invalid Ed25519 key data")
    return b"ssh-ed25519 " + base64.b64encode(blob) + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-key", required=True, type=Path, metavar="FILE.pub")
    parser.add_argument(
        "--admin-ip",
        type=ipaddress.IPv4Address,
        help="Allow SSH from this IPv4 address",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / ".local/twiggygenie-oci.zip"
    )
    args = parser.parse_args()
    output = args.output
    if output.suffix.lower() != ".zip":
        parser.error("--output must end in .zip")
    source = ROOT / "deploy/oci"
    try:
        files = {
            "admin.pub": public_key(args.public_key),
            "main.tf": (source / "main.tf").read_bytes(),
            "bootstrap.sh": (source / "bootstrap.sh")
            .read_bytes()
            .replace(b"\r\n", b"\n"),
        }
        if args.admin_ip is not None:
            files["admin.cidr"] = f"{args.admin_ip}/32\n".encode("ascii")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent) as work:
            package = Path(work) / "stack.zip"
            with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, contents in files.items():
                    archive.writestr(name, contents)
            package.replace(output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(output)


if __name__ == "__main__":
    main()
