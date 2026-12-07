import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_sandbox.config import Config


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = Config()
        self.assertIsNone(cfg.data_dir)
        self.assertEqual(cfg.max_cpu_seconds, 10)
        self.assertEqual(cfg.max_memory_mb, 512)
        self.assertEqual(cfg.max_wall_seconds, 30)
        self.assertEqual(cfg.max_output_bytes, 65536)
        self.assertIn("run_shell", cfg.allowed_tools)
        self.assertEqual(cfg.allowed_network_hosts, ())

    def test_env_values_used(self):
        env = {
            "AGENT_SANDBOX_MAX_CPU_SECONDS": "3",
            "AGENT_SANDBOX_MAX_WALL_SECONDS": "7",
            "AGENT_SANDBOX_ALLOWED_NETWORK_HOSTS": "example.com, api.test.org",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env()
        self.assertEqual(cfg.max_cpu_seconds, 3)
        self.assertEqual(cfg.max_wall_seconds, 7)
        self.assertEqual(cfg.allowed_network_hosts, ("example.com", "api.test.org"))

    def test_explicit_kwargs_win_over_env(self):
        env = {"AGENT_SANDBOX_MAX_CPU_SECONDS": "3"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env(max_cpu_seconds=42)
        self.assertEqual(cfg.max_cpu_seconds, 42)

    def test_none_kwarg_does_not_override_env(self):
        env = {"AGENT_SANDBOX_MAX_CPU_SECONDS": "3"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env(max_cpu_seconds=None)
        self.assertEqual(cfg.max_cpu_seconds, 3)

    def test_env_data_dir(self):
        with mock.patch.dict(
            os.environ, {"AGENT_SANDBOX_DATA_DIR": "/tmp/from-env"}, clear=False
        ):
            cfg = Config.from_env()
        self.assertEqual(cfg.data_dir, Path("/tmp/from-env"))

    def test_explicit_data_dir_wins(self):
        with mock.patch.dict(
            os.environ, {"AGENT_SANDBOX_DATA_DIR": "/tmp/from-env"}, clear=False
        ):
            cfg = Config.from_env(data_dir=Path("/tmp/explicit"))
        self.assertEqual(cfg.data_dir, Path("/tmp/explicit"))

    def test_invalid_int_env_falls_back_to_default(self):
        with mock.patch.dict(
            os.environ, {"AGENT_SANDBOX_MAX_CPU_SECONDS": "not-a-number"}, clear=False
        ):
            cfg = Config.from_env()
        self.assertEqual(cfg.max_cpu_seconds, 10)

    def test_resolve_data_dir_uses_temp_not_home(self):
        cfg = Config()
        resolved = cfg.resolve_data_dir()
        self.assertEqual(resolved.parent, Path(tempfile.gettempdir()))
        self.assertNotIn(str(Path.home()), str(resolved))

    def test_resolve_data_dir_uses_explicit(self):
        cfg = Config(data_dir=Path("/tmp/explicit-dir"))
        self.assertEqual(cfg.resolve_data_dir(), Path("/tmp/explicit-dir"))

    def test_allowed_tools_env_parsing(self):
        with mock.patch.dict(
            os.environ,
            {"AGENT_SANDBOX_ALLOWED_TOOLS": "read_file, calc"},
            clear=False,
        ):
            cfg = Config.from_env()
        self.assertEqual(cfg.allowed_tools, ("read_file", "calc"))


if __name__ == "__main__":
    unittest.main()
