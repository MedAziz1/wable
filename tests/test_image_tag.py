"""Tests for content-hashed runtime image tags."""

import tempfile
import unittest
from pathlib import Path

from wable.core.utils import image_tag


class ImageTagTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        self.dockerfile = root / "Dockerfile"
        self.zip_file = root / "lithops_cloudrun.zip"
        self.tools = root / "tools.sh"
        self.dockerfile.write_text("FROM python:3.12\n")
        self.zip_file.write_bytes(b"zip-bytes")
        self.tools.write_text("#!/bin/sh\napt install nmap\n")

    def test_same_inputs_give_same_tag(self):
        tag1 = image_tag(self.dockerfile, self.zip_file, self.tools)
        tag2 = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.assertEqual(tag1, tag2)

    def test_tag_is_short_hex(self):
        tag = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.assertEqual(len(tag), 12)
        int(tag, 16)  # raises if not hex

    def test_changed_dockerfile_changes_tag(self):
        before = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.dockerfile.write_text("FROM python:3.13\n")
        after = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.assertNotEqual(before, after)

    def test_changed_tools_script_changes_tag(self):
        before = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.tools.write_text("#!/bin/sh\napt install nuclei\n")
        after = image_tag(self.dockerfile, self.zip_file, self.tools)
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
