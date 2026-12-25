"""PB-2104: rules for the tracked Compose files and Dockerfiles that a review can easily miss."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def services(name):
    """Top-level service blocks of a tracked Compose file, as text (PyYAML is not a dependency)."""
    body = (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n").split("\nservices:\n", 1)[-1]
    body = body.removeprefix("services:\n")
    body = re.split(r"\n(?=[a-z])", body)[0]
    return {block.split(":", 1)[0].strip(): block for block in re.split(r"\n(?=  [a-z][a-z-]*:\n)", "\n" + body) if block.strip()}


def test_every_service_runs_restricted():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    shared = compose.split("\nservices:", 1)[0]
    for rule in ("no-new-privileges:true", "cap_drop: [ALL]", "read_only: true", "pids_limit:", "max-size:"):
        assert rule in shared
    blocks = services("compose.yaml")
    assert {"db", "migrate", "api", "web", "repository-worker", "integration-worker"} <= set(blocks)
    for name, block in blocks.items():
        assert "<<: *hardening" in block and "mem_limit:" in block and "tmpfs:" in block, name
        assert name == "migrate" or "healthcheck:" in block, name
    for name, service in (("compose.telemetry.yaml", "collector"), ("compose.mcp.yaml", "mcp")):
        block = services(name)[service]
        for rule in ("no-new-privileges:true", "cap_drop: [ALL]", "read_only: true", "pids_limit:", "mem_limit:", "max-size:"):
            assert rule in block, (name, rule)


def test_production_requires_integration_settings_outside_the_release():
    blocks = services("compose.production.yaml")
    assert set(blocks) == {"api", "integration-worker"}
    for block in blocks.values():
        assert "path: ${INTEGRATION_ENV_FILE:?" in block and "required: true" in block


def test_images_have_a_digest_and_no_exact_alpine_package_versions():
    for path in (ROOT / "apps/backend/Dockerfile", ROOT / "apps/web/Dockerfile",
                 ROOT / "deploy/postgres.Dockerfile", ROOT / "deploy/collector.Dockerfile"):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        for source in re.findall(r"^FROM (\S+)", text, re.M):
            assert "@sha256:" in source or source == "runtime", (path.name, source)
        # Alpine drops a package version as soon as a newer one appears, so an exact pin breaks the next build.
        steps = text.replace("\\\n", " ").splitlines()
        assert not [step for step in steps if "apk " in step and re.search(r"[a-z0-9]=\d", step)], path.name


def test_no_release_automation_outside_this_repository():
    names = ["compose.yaml", ".env.example", *(path.name for path in ROOT.glob("compose.*.yaml"))]
    for name in names:
        assert "APPOPS" not in (ROOT / name).read_text(encoding="utf-8").upper(), name
    assert not (ROOT / "deploy" / "appops").exists()


def test_the_services_receive_the_settings_they_read():
    blocks = services("compose.yaml")
    for name in ("OIDC_AUTHORIZED_PARTIES", "PROJECTBOARD_AGENT_DAILY_TASKS", "HERMES_TYPED_HANDOFF_REQUIRED",
                 "HERMES_EXECUTION_QUEUE_HOURS", "PROJECTBOARD_TIME_ZONE"):
        assert f"      {name}: ${{{name}:-" in blocks["api"], name
    # The image has a default too; a name without a value in Compose would remove it, so both state the same networks.
    trusted = re.search(r"^      FORWARDED_ALLOW_IPS: \$\{FORWARDED_ALLOW_IPS:-(\S+)\}$", blocks["api"], re.M)[1]
    image = re.search(r"^ENV FORWARDED_ALLOW_IPS=(\S+)", (ROOT / "apps/backend/Dockerfile").read_text(encoding="utf-8"), re.M)
    assert image is None or image[1] == trusted
    # This worker creates the recurring tasks and must agree with the API on the date.
    assert "      PROJECTBOARD_TIME_ZONE: ${PROJECTBOARD_TIME_ZONE:-" in blocks["integration-worker"]
    assert "      GITEA_ISSUE_BOT:" in blocks["repository-worker"]


WORKFLOWS = sorted((ROOT / ".gitea" / "workflows").glob("*.yml"))


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_workflows_do_not_run_for_forks_and_never_cancel_main(path):
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    jobs = re.split(r"\n(?=  [a-z][a-z0-9-]*:\n)", "\n" + text.split("\njobs:\n", 1)[1])
    for job in filter(str.strip, jobs):
        assert re.search(r"\n    if: .*head\.repo\.full_name == git(hub|ea)\.repository", job), job.splitlines()[:2]
    group = re.search(r"\n  group: (.*)", text)[1]
    # On a branch every run has a group of its own; a workflow for pull requests alone has no such run.
    assert "run_id" in group or not re.search(r"\n  (push|workflow_dispatch):", text)
