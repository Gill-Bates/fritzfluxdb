#!/usr/bin/env python3
#
# tests/test_private_package_checks.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""The private gillbates-* packages must leave the build as compiled code only.
The wheel/tree allowlist is exercised directly.
"""

import importlib.util
import struct
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


allowlist = _load("check_private_packages", PROJECT_ROOT / "docker" / "check_private_packages.py")

SO = "gillbates_geoip/_core.cpython-314-x86_64-linux-gnu.so"


class AllowlistTests(unittest.TestCase):
    def test_compiled_module_stub_and_metadata_pass(self):
        for name in (
            SO,
            "gillbates_geoip/__init__.py",
            "gillbates_geoip/py.typed",
            "gillbates_geoip-0.12.0.dist-info/METADATA",
        ):
            self.assertIsNone(allowlist.file_problem(name, installed=False), name)

    def test_sources_and_stray_files_fail(self):
        for name in (
            "gillbates_geoip/core.py",
            "gillbates_geoip/core.pyx",
            "gillbates_geoip/core.c",
            "gillbates_geoip/__pycache__/x.cpython-314.pyc",
            "gillbates_geoip/_core.pyi",
            "stray.py",
        ):
            self.assertIsNotNone(allowlist.file_problem(name, installed=True), name)

    def test_nested_subpackage_follows_the_top_level_rules(self):
        sub = "gillbates_geoip/tr064/"
        for name in (sub + "__init__.py", sub + "py.typed", sub + "_x.cpython-314-x86_64-linux-gnu.so"):
            self.assertIsNone(allowlist.file_problem(name, installed=True), name)
        for name in (
            sub + "core.py",
            sub + "core.c",
            sub + "notes.txt",
            sub + "__pycache__/a.pyc",
            sub + "deeper/core.py",
            sub + "deeper/data.json",
            "gillbates_geoip/../evil/__init__.py",
            "gillbates_geoip/./__init__.py",
            "gillbates_geoip//__init__.py",
            "gillbates_geoip/-x/__init__.py",
        ):
            self.assertIsNotNone(allowlist.file_problem(name, installed=True), name)
        self.assertIsNone(allowlist.file_problem(sub + "deeper/__init__.py", installed=True))

    def test_nested_init_and_so_get_the_content_checks(self):
        sub = "gillbates_geoip/tr064/"
        stub = b"from ._x import y\n"
        self.assertEqual(allowlist.read_checks(sub + "__init__.py", stub), [])
        self.assertTrue(allowlist.read_checks(sub + "deeper/__init__.py", b"def f():\n    return 1\n"))
        so = sub + "_x.cpython-314-x86_64-linux-gnu.so"
        self.assertTrue(allowlist.read_checks(so, b"not an elf", require_stripped=True))

    def test_init_may_only_reexport(self):
        self.assertEqual(allowlist.init_problems('"""Doc."""\nfrom ._core import lookup\n__all__ = ["lookup"]\n'), [])
        self.assertTrue(allowlist.init_problems("def lookup():\n    return 1\n"))
        self.assertTrue(allowlist.init_problems("import os\n"))

    def test_unstripped_and_non_elf_files_fail(self):
        self.assertTrue(allowlist.unstripped_sections(b"not an elf"))

    def test_compressed_debug_sections_fail(self):
        data = bytearray(0x40 + 2 * 64)
        data[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<Q10xHHH", data, 0x28, 0x40, 64, 2, 1)
        struct.pack_into("<I20xQQ", data, 0x40 + 64, 1, len(data), 0)
        data.extend(b"\0.zdebug_info\0")
        self.assertIn(".zdebug_info", allowlist.unstripped_sections(bytes(data)))

    def test_malformed_elf_tables_report_a_problem_instead_of_raising(self):
        header = b"\x7fELF\x02\x01" + bytes(0x40 - 6)
        self.assertTrue(allowlist.unstripped_sections(header[:0x30]))
        bad_table = bytearray(header)
        bad_table[0x28:0x30] = (0x1000).to_bytes(8, "little")
        bad_table[0x3A:0x3E] = (64).to_bytes(2, "little") + (1).to_bytes(2, "little")
        self.assertTrue(allowlist.unstripped_sections(bytes(bad_table)))

    def test_direct_url_must_start_with_the_local_wheel_prefix(self):
        name = "gillbates_geoip-0.12.0.dist-info/direct_url.json"
        good = b'{"url": "file:///tmp/libs-wheels/x.whl"}'
        self.assertEqual(allowlist.read_checks(name, good), [])
        for bad in (b'{"url": "https://evil.invalid/?ref=file:///tmp/libs-wheels/"}', b"\xff", b"[]", b"{}"):
            self.assertTrue(allowlist.read_checks(name, bad), bad)


PACKAGE = {
    "gillbates_geoip/__init__.py": b'"""Doc."""\nfrom ._core import lookup\n',
    "gillbates_geoip/py.typed": b"",
    SO: b"\x7fELF",
    "gillbates_geoip-0.12.0.dist-info/METADATA": b"License-Expression: MIT\nLicense-File: LICENSE\n",
    "gillbates_geoip-0.12.0.dist-info/licenses/LICENSE": b"license text",
}
FLAGS_LICENSE = b"flags license"
FLAGS = {
    "gillbates_country_flags/__init__.py": b"",
    "gillbates_country_flags/_flags.cpython-314-x86_64-linux-gnu.so": b"\x7fELF",
    "gillbates_country_flags/flags/LICENSE": FLAGS_LICENSE,
    "gillbates_country_flags-0.2.0.dist-info/METADATA": (
        b"License-Expression: MIT\nLicense-File: LICENSE\nLicense-File: src/gillbates_country_flags/flags/LICENSE\n"
    ),
    "gillbates_country_flags-0.2.0.dist-info/licenses/LICENSE": b"license text",
    "gillbates_country_flags-0.2.0.dist-info/licenses/src/gillbates_country_flags/flags/LICENSE": FLAGS_LICENSE,
}


class LicenseAndStripTests(unittest.TestCase):
    def analyse(self, files, **kwargs):
        return allowlist.analyse(files, installed=False, require_stripped=kwargs.get("require_stripped", False))

    def test_a_package_with_its_declared_licenses_passes(self):
        self.assertEqual(self.analyse({**PACKAGE, **FLAGS}), ([], 2))

    def test_each_package_requires_a_native_module(self):
        files = {name: content for name, content in {**PACKAGE, **FLAGS}.items() if not name.startswith("gillbates_country_flags/_flags.")}
        self.assertTrue(any("gillbates_country_flags: no native module" in problem for problem in self.analyse(files)[0]))
        metadata_only = {name: content for name, content in PACKAGE.items() if ".dist-info/" in name}
        self.assertTrue(any("gillbates_geoip: no native module" in problem for problem in self.analyse(metadata_only)[0]))

    def test_a_missing_or_undeclared_license_file_fails(self):
        missing = {k: v for k, v in PACKAGE.items() if not k.endswith("licenses/LICENSE")}
        self.assertTrue(any("missing" in p for p in self.analyse(missing)[0]))
        undeclared = {**PACKAGE, "gillbates_geoip-0.12.0.dist-info/METADATA": b"License-Expression: MIT\n"}
        self.assertTrue(any("no License-File" in p for p in self.analyse(undeclared)[0]))

    def test_the_bundled_third_party_license_must_stay_unchanged(self):
        changed = {**FLAGS, "gillbates_country_flags/flags/LICENSE": b"edited"}
        self.assertTrue(any("differs" in p for p in self.analyse(changed)[0]))

    def test_a_nested_subpackage_passes_and_a_source_module_in_it_fails(self):
        sub = "gillbates_geoip/tr064/"
        nested = {
            **PACKAGE,
            sub + "__init__.py": b"from ._x import y\n",
            sub + "_x.cpython-314-x86_64-linux-gnu.so": b"\x7fELF",
        }
        self.assertEqual(self.analyse(nested), ([], 1))
        for bad in (sub + "core.py", sub + "deeper/core.py", sub + "core.c"):
            self.assertTrue(any("allowlist" in p for p in self.analyse({**nested, bad: b""})[0]), bad)
        stubless = {**nested, sub + "__init__.py": b"def f():\n    return 1\n"}
        self.assertTrue(any("not a re-export" in p for p in self.analyse(stubless)[0]))
        unstripped = {**nested, sub + "_x.cpython-314-x86_64-linux-gnu.so": b"\x7fELF"}
        self.assertTrue(self.analyse(unstripped, require_stripped=True)[0])

    def test_the_symbol_table_is_only_enforced_on_request(self):
        self.assertEqual(allowlist.read_checks(SO, b"not an elf"), [])
        self.assertTrue(allowlist.read_checks(SO, b"not an elf", require_stripped=True))
