import unittest

from agent_sandbox.config import Config
from agent_sandbox.policy import CapabilityPolicy


def policy(**kwargs):
    return CapabilityPolicy(Config(**kwargs))


class TestPolicy(unittest.TestCase):
    def test_allowlisted_tool_allowed(self):
        self.assertTrue(policy().check_tool("calc").allowed)

    def test_unknown_tool_denied(self):
        decision = policy().check_tool("delete_everything")
        self.assertFalse(decision.allowed)
        self.assertIn("not allowlisted", decision.reason)

    def test_tool_removed_from_allowlist_denied(self):
        p = policy(allowed_tools=("calc",))
        self.assertFalse(p.check_tool("run_shell").allowed)

    def test_rm_rf_denied(self):
        self.assertFalse(policy().check_shell_command("rm -rf /tmp/x").allowed)

    def test_rm_rf_with_flags_denied(self):
        self.assertFalse(policy().check_shell_command("rm -fr /").allowed)

    def test_mkfs_denied(self):
        self.assertFalse(policy().check_shell_command("mkfs.ext4 /dev/sda1").allowed)

    def test_shutdown_denied(self):
        self.assertFalse(policy().check_shell_command("shutdown -h now").allowed)

    def test_sudo_denied(self):
        self.assertFalse(policy().check_shell_command("sudo apt update").allowed)

    def test_forkbomb_denied(self):
        self.assertFalse(policy().check_shell_command(":(){ :|:& };:").allowed)

    def test_device_write_denied(self):
        self.assertFalse(policy().check_shell_command("echo x > /dev/sda").allowed)

    def test_curl_non_allowlisted_host_denied(self):
        decision = policy().check_shell_command("curl https://evil.example/x")
        self.assertFalse(decision.allowed)
        self.assertIn("not in the network allowlist", decision.reason)

    def test_curl_allowlisted_host_allowed(self):
        p = policy(allowed_network_hosts=("example.com",))
        self.assertTrue(p.check_shell_command("curl https://example.com/x").allowed)

    def test_wget_non_allowlisted_host_denied(self):
        self.assertFalse(policy().check_shell_command("wget https://x.io/f").allowed)

    def test_safe_command_allowed(self):
        self.assertTrue(policy().check_shell_command("echo hello").allowed)
        self.assertTrue(policy().check_shell_command("ls -la").allowed)

    def test_approval_gating(self):
        p = policy()
        self.assertTrue(p.needs_approval("write_file"))
        self.assertTrue(p.needs_approval("run_shell"))
        self.assertFalse(p.needs_approval("read_file"))
        self.assertFalse(p.needs_approval("calc"))
        self.assertFalse(p.needs_approval("run_python"))

    def test_relative_path_ok(self):
        self.assertTrue(CapabilityPolicy.check_relative_path("notes/a.txt").allowed)

    def test_absolute_path_denied(self):
        self.assertFalse(CapabilityPolicy.check_relative_path("/etc/passwd").allowed)

    def test_traversal_denied(self):
        self.assertFalse(CapabilityPolicy.check_relative_path("../escape.txt").allowed)
        self.assertFalse(
            CapabilityPolicy.check_relative_path("a/../../escape.txt").allowed
        )

    def test_empty_path_denied(self):
        self.assertFalse(CapabilityPolicy.check_relative_path("").allowed)


if __name__ == "__main__":
    unittest.main()
