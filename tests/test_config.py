"""Settings loader: .env and Streamlit secrets fill missing variables only; real environment always wins; values never returned."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from asknone_hospital import config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = Path(self.tmp.name) / ".env"

    def test_parse_handles_comments_quotes_export_and_blank_values(self):
        self.env.write_text('# c\n\nA=1\nexport B="two words"\nC=\'x#y\'\nD=val # trailing\nE=\nnot a line\n', encoding="utf-8")
        self.assertEqual(config.parse_env_file(self.env), {"A": "1", "B": "two words", "C": "x#y", "D": "val", "E": ""})

    def test_env_file_never_overrides_real_environment_and_returns_names_only(self):
        self.env.write_text("ASKNONE_TEST_X=fromfile\nASKNONE_TEST_Y=fromfile\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"ASKNONE_TEST_X": "real"}, clear=False):
            os.environ.pop("ASKNONE_NO_DOTENV", None)
            filled = config.load(self.env)
            self.assertEqual(os.environ["ASKNONE_TEST_X"], "real")
            self.assertEqual(os.environ["ASKNONE_TEST_Y"], "fromfile")
            self.assertEqual(filled, ["ASKNONE_TEST_Y"])
        os.environ.pop("ASKNONE_TEST_Y", None)
        os.environ["ASKNONE_NO_DOTENV"] = "1"

    def test_streamlit_secrets_fill_known_keys_and_a_missing_secrets_file_is_harmless(self):
        class Missing:
            def __contains__(self, k):
                raise FileNotFoundError("no secrets.toml")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASKNONE_NO_DOTENV", None)
            os.environ.pop("ASKNONE_LLM_FAST_MODEL", None)
            self.assertEqual(config.load(Path(self.tmp.name) / "none", secrets=Missing()), [])
            filled = config.load(Path(self.tmp.name) / "none", secrets={"ASKNONE_LLM_FAST_MODEL": "claude-haiku-5-5", "OTHER": "x"})
            self.assertEqual(filled, ["ASKNONE_LLM_FAST_MODEL"])
            self.assertNotIn("OTHER", os.environ)
        os.environ["ASKNONE_NO_DOTENV"] = "1"

    def test_tests_never_read_a_developers_env_file(self):
        self.env.write_text("ASKNONE_TEST_Z=1\n", encoding="utf-8")
        self.assertEqual(config.load(self.env), [])
        self.assertNotIn("ASKNONE_TEST_Z", os.environ)

    def test_env_example_lists_every_setting_without_a_real_key(self):
        example = config.parse_env_file(config.ROOT / ".env.example")
        for key in config.KNOWN:
            self.assertIn(key, example)
        self.assertEqual(example["ANTHROPIC_API_KEY"], "")
        self.assertEqual(example["ASKNONE_USE_LLM"], "0")
