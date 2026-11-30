"""Check engine evidence from the separately trusted local operator adapter."""

import re

from .oci import WORKER_CMD, WORKER_ENV


def container_evidence(container, config_digest, image_digest, *, validation, service=None):
    host = container["HostConfig"]
    config = container["Config"]
    if (container["Image"] not in {config_digest, image_digest} or not container["State"]["Running"]
        or config["User"] != "999:999" or config["Cmd"] != WORKER_CMD or config.get("Entrypoint")
        or host["Privileged"] or not host["ReadonlyRootfs"] or host.get("CapAdd")
        or "ALL" not in host["CapDrop"] or not any(s.startswith("no-new-privileges") for s in host["SecurityOpt"])
        or host["Memory"] != 192 * 1024 * 1024 or host["NanoCpus"] != 500_000_000 or host["PidsLimit"] != 32
        or host.get("PortBindings") or host.get("Devices") or host.get("PidMode") == "host"
        or host.get("IpcMode") == "host" or host.get("CgroupnsMode") == "host" or host.get("Binds")
        or host.get("UTSMode") == "host" or host.get("Tmpfs") != {"/tmp": "rw,noexec,nosuid,size=8m"}):
        raise ValueError("Container evidence does not satisfy the trusted resource profile")
    names = set(container["NetworkSettings"]["Networks"])
    labels = config.get("Labels") or {}
    project = labels.get("org.ump.project", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project):
        raise ValueError("Container is outside the scoped operator project")
    env = set(config.get("Env", ()))
    expected_env = set(WORKER_ENV)
    if validation:
        expected_env.add("UMP_VALIDATE_ONLY=1")
    if env != expected_env:
        raise ValueError("Container runtime configuration does not match the approved image")
    if not re.fullmatch(r"[0-9a-f]{64}", container["Id"]):
        raise ValueError("Invalid engine container identity")
    mounts = container["Mounts"]
    if validation:
        if names != {f"{project}_factory-test"} or mounts or "UMP_VALIDATE_ONLY=1" not in env:
            raise ValueError("Validation must run with an isolated network and without mounted credentials")
    elif (names != {f"{project}_bus", f"{project}_artifacts"} or any(s.startswith("UMP_VALIDATE_ONLY=") for s in env)
          or len(mounts) != 1 or mounts[0]["Type"] != "volume" or mounts[0]["RW"]
          or mounts[0]["Destination"] != "/run/ump/identity" or mounts[0]["Name"] != f"{project}_p3-{service}"
          or labels.get("org.ump.service") != service):
        raise ValueError("Deployment uses an unauthorized network, credential mount or configuration")
    return container["Id"]
