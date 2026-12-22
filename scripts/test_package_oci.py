"""Run the CLI in an isolated fixture project with synthetic SSH data."""

import base64
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HEADER = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
PUBLIC = b"ssh-ed25519 " + base64.b64encode(HEADER + bytes(range(32)))


class PackageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.script = root / "scripts/package_oci.py"
        self.script.parent.mkdir()
        shutil.copyfile(Path(__file__).with_name("package_oci.py"), self.script)
        self.cwd = root / "deploy/oci"
        self.cwd.mkdir(parents=True)
        (self.cwd / "main.tf").write_bytes(b"terraform {}\n")
        (self.cwd / "bootstrap.sh").write_bytes(b"#!/bin/bash\r\nset -eu\r\n")
        (self.cwd / "admin.cidr").write_bytes(b"0.0.0.0/0")
        (self.cwd / ".env").write_bytes(b"unrelated")
        self.key = self.cwd / "test key.pub"
        self.key.write_bytes(PUBLIC + b" private comment\r\n")
        self.output = root / ".local/twiggygenie-oci.zip"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, self.script, "--public-key", self.key, *args],
            cwd=self.cwd,
            check=False,
            capture_output=True,
            timeout=10,
        )

    def test_default_package_omits_ssh_rule_and_comment(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.output) as archive:
            self.assertCountEqual(
                archive.namelist(), ["main.tf", "bootstrap.sh", "admin.pub"]
            )
            self.assertEqual(archive.read("admin.pub"), PUBLIC + b"\n")
            self.assertEqual(archive.read("main.tf"), b"terraform {}\n")
            self.assertEqual(archive.read("bootstrap.sh"), b"#!/bin/bash\nset -eu\n")

    def test_explicit_output_and_single_admin_address(self):
        result = self.cli("--admin-ip", "192.0.2.7", "--output", "custom.zip")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.output.exists())
        with zipfile.ZipFile(self.cwd / "custom.zip") as archive:
            self.assertCountEqual(
                archive.namelist(),
                ["main.tf", "bootstrap.sh", "admin.pub", "admin.cidr"],
            )
            self.assertEqual(archive.read("admin.cidr"), b"192.0.2.7/32\n")

    def test_rejects_private_multiple_and_malformed_keys(self):
        for key in (
            b"-----BEGIN OPENSSH PRIVATE KEY-----",
            PUBLIC + b"\n" + PUBLIC,
            b"ssh-rsa AAAA",
            b"ssh-ed25519 !",
            b"ssh-ed25519 " + base64.b64encode(HEADER),
        ):
            with self.subTest(key=key):
                self.key.write_bytes(key)
                result = self.cli()
                self.assertEqual(result.returncode, 2)
                self.assertNotIn(key, result.stderr)
                self.assertFalse(self.output.exists())

    def test_rejects_non_pub_input_and_non_zip_output(self):
        self.assertEqual(self.cli("--output", self.key).returncode, 2)
        self.assertTrue(self.key.read_bytes().startswith(PUBLIC))
        self.key = self.key.rename(self.key.with_suffix(""))
        self.assertEqual(self.cli().returncode, 2)
        self.assertFalse(self.output.exists())

    def test_invalid_address_or_missing_source_preserves_previous_zip(self):
        self.output.parent.mkdir()
        self.output.write_bytes(b"previous")
        for address in ("0.0.0.0/0", "192.0.2.7/32", "::1", "localhost"):
            self.assertEqual(self.cli("--admin-ip", address).returncode, 2)
        (self.cwd / "bootstrap.sh").unlink()
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.output.read_bytes(), b"previous")


if __name__ == "__main__":
    unittest.main()
