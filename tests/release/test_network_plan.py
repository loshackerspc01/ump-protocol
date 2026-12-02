from ipaddress import IPv4Network
import unittest

from network_plan import allocate, host_network


def network(subnet, project="other", name="bus"):
    return {
        "Id": "123456789abc123456789abc",
        "Driver": "bridge",
        "IPAM": {"Config": [{"Subnet": subnet}]},
        "Labels": {"com.docker.compose.project": project, "com.docker.compose.network": name},
    }


class NetworkPlanTest(unittest.TestCase):
    def plan(self, names, docker=(), routes=(), previous=None, pool="10.248.0.0/24"):
        result = allocate(names, IPv4Network(pool), docker, routes, previous or {}, "ump-local")
        return {name: value["ipam"]["config"][0]["subnet"] for name, value in result.items()}

    def test_allocates_around_docker_networks_and_host_routes(self):
        self.assertEqual(
            self.plan(["ui", "bus", "bus"], [network("10.248.0.0/27")], ["10.248.0.32/27\ten0"]),
            {"bus": "10.248.0.64/27", "ui": "10.248.0.96/27"},
        )
        self.assertEqual(host_network("192.168.50"), IPv4Network("192.168.50.0/24"))

    def test_reuses_networks_and_ignores_their_own_linux_bridge_routes(self):
        prior = {"bus": IPv4Network("10.248.0.64/27")}
        self.assertEqual(self.plan(["bus"], [network("10.248.0.64/27", "ump-local")],
                                   ["10.248.0.64/27\tbr-123456789abc"], prior),
                         {"bus": "10.248.0.64/27"})

    def test_detects_conflicting_routes_for_networks_already_in_use(self):
        prior = {"bus": IPv4Network("10.248.0.64/27")}
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.plan(["bus"], [network("10.248.0.64/27", "ump-local")], ["10.248.0.64/27\tutun0"], prior)

    def test_reserves_a_different_subnet_after_an_unused_choice_races(self):
        prior = {"bus": IPv4Network("10.248.0.0/27")}
        self.assertEqual(self.plan(["bus"], [network("10.248.0.0/27")], previous=prior),
                         {"bus": "10.248.0.32/27"})

    def test_refuses_owned_networks_outside_the_saved_plan(self):
        with self.assertRaisesRegex(ValueError, "saved plan"):
            self.plan(["bus"], [network("10.248.0.0/27", "ump-local")])

    def test_refuses_exhausted_or_public_pools(self):
        with self.assertRaisesRegex(ValueError, "insufficient"):
            self.plan(["ui", "bus"], pool="10.248.0.0/27")
        with self.assertRaisesRegex(ValueError, "private"):
            self.plan(["bus"], pool="8.8.8.0/24")


if __name__ == "__main__":
    unittest.main()
