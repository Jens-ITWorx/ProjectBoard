"""Regression tests for the disposable Compose build plan."""
import runpy
import unittest
from pathlib import Path

plan = runpy.run_path(str(Path(__file__).with_name("build-ci-stack.py")))["plan"]


class BuildPlanTest(unittest.TestCase):
    def setUp(self):
        self.project = "pb-e2e-42"
        self.services = {
            "api": {"build": {"context": "./backend"}},
            "migrate": {"build": {"context": "./backend"}},
            "integration-worker": {"build": {"context": "./backend"}},
            "mcp": {"build": {"context": "./backend"}},
            "web": {"build": {"context": "./web"}},
            "oidc": {"image": "python:3.12-alpine"},
        }
        self.config = {"name": self.project, "services": self.services}

    def test_exact_reuse(self):
        self.assertEqual(plan(self.config, self.project),
                         (["api", "web"], ["migrate", "integration-worker", "mcp"]))

    def test_different_build_or_platform_requires_independent_target(self):
        self.services["migrate"]["build"]["target"] = "migrations"
        self.services["integration-worker"]["platform"] = "linux/arm64"
        self.assertEqual(plan(self.config, self.project)[1], ["mcp"])

    def test_rejects_production_and_named_tags(self):
        with self.assertRaises(ValueError):
            plan(dict(self.config, name="production"), "production")
        self.services["api"]["image"] = "production:latest"
        with self.assertRaises(ValueError):
            plan(self.config, self.project)


if __name__ == "__main__":
    unittest.main()
