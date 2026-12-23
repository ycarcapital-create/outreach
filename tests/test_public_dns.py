from asimo_outreach.public_dns import connect_host


def test_connect_host_keeps_public_system_address():
    chosen = connect_host(
        "smtp.example.com",
        system_lookup=lambda _host: ["178.172.174.232"],
        public_lookup=lambda _host: ["1.1.1.1"],
    )
    assert chosen == "178.172.174.232"


def test_connect_host_replaces_sandbox_address_with_public_dns():
    chosen = connect_host(
        "smtp.example.com",
        system_lookup=lambda _host: ["198.18.128.1"],
        public_lookup=lambda _host: ["178.172.174.232"],
    )
    assert chosen == "178.172.174.232"


def test_connect_host_keeps_literal_ip():
    assert connect_host("178.172.174.232") == "178.172.174.232"
