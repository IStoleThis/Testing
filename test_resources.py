import io
import json
import tarfile
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import main


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.context.enter_context(redirect_stdout(io.StringIO()))
        for name, value in {
            "RESOURCE_DIRECTORY": str(self.root),
            "VERSION_JSON_PATH": str(self.root / "version.json"),
            "ALTSERVER_PATH": str(self.root / "AltServer"),
            "NETMUXD_PATH": str(self.root / "netmuxd"),
            "ALTSTORE_PATH": str(self.root / "AltStore.ipa"),
            "PAIRING_HELPER_PATH": str(self.root / "altserver-pairing"),
            "PAIRING_HELPER_IS_AVAILABLE": False,
            "Latest_Pairing_Version": "",
            "Pairing_Helper_URL": "",
            "LOOPBACK_HELPER_PATH": str(self.root / "altserver-loopback"),
            "LOOPBACK_HELPER_IS_AVAILABLE": False,
            "Latest_Loopback_Version": "",
            "Loopback_Helper_URL": "",
            "NETMUXD_IS_AVAILABLE": True,
            "Netmuxd_is_on": True,
            "Version_Fetched": False,
        }.items():
            self.context.enter_context(patch.object(main, name, value))

    def fetch_version(self, arch):
        responses = [
            {"apps": [{"versions": [{"version": "2.3", "downloadURL": "ipa"}]}]},
            {"tag_name": "v0.0.5"},
        ]
        if arch in main.PATCHED_ALTSERVER_ARCHS:
            # The patched AltServer comes from this repository's release, not NyaMisty's latest release
            del responses[1]
        with patch.object(main, "ARCH", arch), \
                patch.object(main, "NETMUXD_IS_AVAILABLE", arch in main.NETMUXD_AVAILABLE_ARCHS), \
                patch.object(main, "PAIRING_HELPER_IS_AVAILABLE", arch in ("x86_64", "aarch64")), \
                patch.object(main, "LOOPBACK_HELPER_IS_AVAILABLE", arch in ("x86_64", "aarch64")), \
                patch.object(main.requests, "get", side_effect=[Mock(json=Mock(return_value=r)) for r in responses]):
            return main.FetchVersion()

    @staticmethod
    def archive(*names):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            for name in names:
                member = tarfile.TarInfo(name)
                content = b"\x7fELFtest"
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        return output.getvalue()

    def test_netmuxd_comes_from_this_repositorys_release(self):
        for arch in ["x86_64", "aarch64"]:
            with self.subTest(arch=arch):
                versions = self.fetch_version(arch)
                self.assertEqual(main.Netmuxd_URL, f"https://github.com/{main.NETMUXD_REPO}/releases/download/"
                                                   f"{main.NETMUXD_RELEASE}/netmuxd-{arch}-unknown-linux-musl.tar.gz")
                self.assertEqual(versions["Netmuxd"], main.NETMUXD_RELEASE)

    def test_release_tag_matches_versions_env(self):
        values = dict(line.split("=", 1) for line in Path(main.__file__).with_name("netmuxd").joinpath(
            "versions.env").read_text().splitlines() if line and not line.startswith("#"))
        self.assertEqual(values["RELEASE_TAG"], main.NETMUXD_RELEASE)

    def test_upstream_netmuxd_is_replaced(self):
        # Recorded as v0.4.4 from jkcoxson/netmuxd, which crashes on processors without AVX
        Path(main.VERSION_JSON_PATH).write_text(json.dumps({"AltServer": main.ALTSERVER_RELEASE, "AltStore": "2.3",
                                                             "Netmuxd": "v0.4.4"}))
        with patch.object(main, "FetchVersion"), patch.object(main, "Version_Fetched", True), \
                patch.object(main, "Latest_AltServer_Version", main.ALTSERVER_RELEASE), \
                patch.object(main, "Latest_AltStore_Version", "2.3"), \
                patch.object(main, "Latest_Netmuxd_Version", main.NETMUXD_RELEASE):
            self.assertTrue(main.CheckUpdate())
        self.assertTrue(main.Nermuxd_Is_Updatable)

    def test_pairing_helper_comes_from_this_repositorys_release(self):
        for arch in ["x86_64", "aarch64"]:
            with self.subTest(arch=arch):
                versions = self.fetch_version(arch)
                self.assertEqual(main.Pairing_Helper_URL, f"https://github.com/{main.PAIRING_HELPER_REPO}/releases/"
                                                          f"download/{main.PAIRING_HELPER_RELEASE}/"
                                                          f"altserver-pairing-{arch}-unknown-linux-musl.tar.gz")
                self.assertEqual(versions["Pairing"], main.PAIRING_HELPER_RELEASE)
        versions = self.fetch_version("armv7")
        self.assertNotIn("Pairing", versions)
        self.assertEqual(main.Pairing_Helper_URL, "")

    def test_pairing_release_tag_matches_versions_env(self):
        values = dict(line.split("=", 1) for line in Path(main.__file__).with_name("pairing").joinpath(
            "versions.env").read_text().splitlines() if line and not line.startswith("#"))
        self.assertEqual(values["RELEASE_TAG"], main.PAIRING_HELPER_RELEASE)

    def test_pairing_helper_archive(self):
        response = Mock(content=self.archive("altserver-pairing"))
        with patch.object(main.requests, "get", return_value=response):
            main.DownloadResource("https://example.invalid/altserver-pairing.tar.gz", main.PAIRING_HELPER_PATH)
        self.assertEqual(Path(main.PAIRING_HELPER_PATH).read_bytes(), b"\x7fELFtest")

    def test_loopback_comes_from_this_repositorys_release(self):
        for arch in ["x86_64", "aarch64"]:
            with self.subTest(arch=arch):
                versions = self.fetch_version(arch)
                self.assertEqual(main.Loopback_Helper_URL, f"https://github.com/{main.LOOPBACK_HELPER_REPO}/releases/"
                                                           f"download/{main.LOOPBACK_HELPER_RELEASE}/"
                                                           f"altserver-loopback-{arch}-unknown-linux-musl.tar.gz")
                self.assertEqual(versions["Loopback"], main.LOOPBACK_HELPER_RELEASE)
        versions = self.fetch_version("armv7")
        self.assertNotIn("Loopback", versions)
        self.assertEqual(main.Loopback_Helper_URL, "")

    def test_loopback_release_tag_matches_versions_env(self):
        values = dict(line.split("=", 1) for line in Path(main.__file__).with_name("loopback").joinpath(
            "versions.env").read_text().splitlines() if line and not line.startswith("#"))
        self.assertEqual(values["RELEASE_TAG"], main.LOOPBACK_HELPER_RELEASE)

    def test_loopback_archive(self):
        response = Mock(content=self.archive("altserver-loopback"))
        with patch.object(main.requests, "get", return_value=response):
            main.DownloadResource("https://example.invalid/altserver-loopback.tar.gz", main.LOOPBACK_HELPER_PATH)
        self.assertEqual(Path(main.LOOPBACK_HELPER_PATH).read_bytes(), b"\x7fELFtest")

    def test_architecture_without_a_build_uses_usb(self):
        self.fetch_version("armv7")
        self.assertEqual(main.Netmuxd_URL, "")

    def test_archive_only_writes_the_selected_executable(self):
        response = Mock(content=self.archive("../unexpected", "nested/netmuxd"))
        with patch.object(main.requests, "get", return_value=response):
            main.DownloadResource("https://example.invalid/netmuxd.tar.gz", main.NETMUXD_PATH)
        self.assertEqual(Path(main.NETMUXD_PATH).read_bytes(), b"\x7fELFtest")
        self.assertEqual([p.name for p in self.root.iterdir()], ["netmuxd"])

    def test_legacy_raw_binary(self):
        with patch.object(main.requests, "get", return_value=Mock(content=b"\x7fELFtest")):
            main.DownloadResource("https://example.invalid/x86_64-linux-netmuxd", main.NETMUXD_PATH)
        self.assertTrue(main.IsValidResource(main.NETMUXD_PATH))

    def test_http_error_preserves_existing_file(self):
        path = Path(main.ALTSERVER_PATH)
        path.write_bytes(b"\x7fELFexisting")
        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError("404")
        with patch.object(main.requests, "get", return_value=response):
            with self.assertRaises(requests.HTTPError):
                main.DownloadResource("https://example.invalid/AltServer", str(path))
        self.assertEqual(path.read_bytes(), b"\x7fELFexisting")

    def test_invalid_payload_and_ambiguous_archive_are_not_saved(self):
        for data in [b"Not Found", self.archive("a/netmuxd", "b/netmuxd")]:
            with self.subTest(data_type="archive" if data.startswith(b"\x1f\x8b") else "text"):
                url = "https://example.invalid/netmuxd.tar.gz" if data.startswith(b"\x1f\x8b") else "raw"
                with patch.object(main.requests, "get", return_value=Mock(content=data)):
                    with self.assertRaises(ValueError):
                        main.DownloadResource(url, main.NETMUXD_PATH)
                self.assertFalse(Path(main.NETMUXD_PATH).exists())

    def test_cached_not_found_is_replaced_before_becoming_executable(self):
        versions = self.fetch_version("x86_64")
        Path(main.VERSION_JSON_PATH).write_text(json.dumps(versions))
        for path in [main.ALTSERVER_PATH]:
            Path(path).write_bytes(b"\x7fELFexisting")
        Path(main.ALTSTORE_PATH).write_bytes(b"PKexisting")
        Path(main.NETMUXD_PATH).write_bytes(b"Not Found")
        response = Mock(content=self.archive("netmuxd"))
        with patch.object(main.requests, "get", return_value=response) as get:
            main.CheckResource()
        get.assert_called_once_with(main.Netmuxd_URL, timeout=120)
        self.assertEqual(Path(main.NETMUXD_PATH).read_bytes(), b"\x7fELFtest")
        self.assertEqual(Path(main.NETMUXD_PATH).stat().st_mode & 0o777, 0o755)


if __name__ == "__main__":
    unittest.main()
