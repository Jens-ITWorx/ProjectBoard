"""Build disposable ProjectBoard CI images once, with job-local tags."""
import json
import os
import re
import subprocess



def docker(*args):
    subprocess.run(["docker", *args], check=True)


def plan(config, project):
    if not re.fullmatch(r"pb-(?:gate|e2e)-[a-z0-9-]+", project) or config["name"] != project:
        raise ValueError("Expected an isolated CI project")
    services = config["services"]
    api = services["api"]
    targets, aliases = [], []
    for name, service in services.items():
        if "build" not in service:
            continue
        if service.get("image"):
            raise ValueError("Explicit image tags require separate qualification")
        if (name in {"migrate", "integration-worker", "repository-worker", "mcp"}
                and service["build"] == api["build"]
                and service.get("platform") == api.get("platform")):
            aliases.append(name)
        else:
            targets.append(name)
    if "api" not in targets:
        raise ValueError("Missing API build")
    return targets, aliases


def main():
    project = os.environ["COMPOSE_PROJECT_NAME"]
    config = json.loads(subprocess.check_output(["docker", "compose", "config", "--format", "json"]))
    targets, aliases = plan(config, project)
    docker("compose", "build", *targets)
    image = subprocess.check_output(
        ["docker", "image", "inspect", "-f", "{{.Id}}", project + "-api"], text=True
    ).strip()
    for alias in aliases:
        docker("image", "tag", image, project + "-" + alias)
    print("Built backend image", image, "reused for", *aliases, flush=True)


if __name__ == "__main__":
    main()
