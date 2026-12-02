"""Allocate local UMP networks without changing the Docker daemon."""
import argparse
from ipaddress import IPv4Network, ip_network
import json
from pathlib import Path
import re

PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
PREFIX = 27


def host_network(route):
    address, _, prefix = route.partition("/")
    parts = address.split(".")
    if not 1 <= len(parts) <= 4 or not all(part.isdecimal() for part in parts):
        return None
    address = ".".join(parts + ["0"] * (4 - len(parts)))
    return IPv4Network(f"{address}/{prefix or 8 * len(parts)}", strict=False)


def allocate(names, pool, docker, routes, previous, project):
    if pool.prefixlen > PREFIX or not any(pool.subnet_of(block) for block in PRIVATE):
        raise ValueError("Use a private IPv4 pool with room for /27 networks")
    used = []
    owned = {}
    bridges = {}
    for network in docker:
        labels = network.get("Labels") or {}
        for record in network["IPAM"].get("Config") or ():
            if not record.get("Subnet"):
                continue
            subnet = ip_network(record["Subnet"], strict=False)
            if subnet.version != 4:
                continue
            key = labels.get("com.docker.compose.network")
            if project and labels.get("com.docker.compose.project") == project:
                if key not in previous or key in owned or previous[key] != subnet:
                    raise ValueError("Existing project network differs from its saved plan")
                owned[key] = subnet
                if network.get("Driver") == "bridge":
                    bridge = (network.get("Options") or {}).get("com.docker.network.bridge.name")
                    bridges[bridge or f"br-{network['Id'][:12]}"] = subnet
            else:
                used.append(subnet)

    unavailable = used
    for route in routes:
        destination, _, bridge = route.partition("\t")
        subnet = host_network(destination)
        if subnet is not None and (bridge not in bridges or not subnet.subnet_of(bridges[bridge])):
            unavailable.append(subnet)
    assignments = {}
    for name, subnet in owned.items():
        if not subnet.subnet_of(pool) or any(subnet.overlaps(block) for block in unavailable):
            raise ValueError(f"Saved subnet {subnet} for {name} overlaps an existing network or route, or is outside the pool")
        assignments[name] = subnet
        unavailable.append(subnet)
    for name, subnet in previous.items():
        if name not in assignments and subnet.subnet_of(pool) and not any(
            subnet.overlaps(block) for block in unavailable
        ):
            assignments[name] = subnet
            unavailable.append(subnet)

    choices = (block for block in pool.subnets(new_prefix=PREFIX)
               if not any(block.overlaps(other) for other in unavailable))
    for name in sorted(set(names) - assignments.keys()):
        try:
            assignments[name] = next(choices)
        except StopIteration:
            raise ValueError("The configured private pool has insufficient free networks") from None
    return {name: {"ipam": {"config": [{"subnet": str(assignments[name])}]}} for name in sorted(set(names))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("project")
    parser.add_argument("pool", type=IPv4Network)
    args = parser.parse_args()
    try:
        names = (args.directory / "names").read_text().splitlines()
        if not names or any(not re.fullmatch(r"[a-z0-9_-]+", name) for name in names):
            raise ValueError("Compose network names are missing or invalid")
        docker = [json.loads(line) for line in (args.directory / "docker").read_text().splitlines()]
        routes = (args.directory / "routes").read_text().splitlines()
        saved = args.directory / "saved.json"
        previous = {} if not saved.exists() else {
            name: IPv4Network(spec["ipam"]["config"][0]["subnet"])
            for name, spec in json.loads(saved.read_text())["networks"].items()
        }
        networks = allocate(names, args.pool, docker, routes, previous, args.project)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"UMP network plan: {error}\n")
    print(json.dumps({"networks": networks}, indent=2))


if __name__ == "__main__":
    main()
