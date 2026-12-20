"""The host network a session declares to the engine, once, from the seed, proxied or not.

Behind a proxy the engine must not read the interfaces of the machine it runs on: a page counts the host candidates and
reads their ranks, so the count of adapters and the presence of IPv6 would describe the host, not the persona. The core
declares the network in one environment variable, ``STEALTHFOX_WEBRTC_NETWORK``, in the form ``v4=<address>;v6=<0|1>``: exactly two
fields, a ``p6`` or a third one is malformed to the engine (``dom/media/webrtc/transport/nr_stealth_network.h``)
(design: ``invisible_WebRTC/notes/declared-interfaces-design.md``):

* ``v4``: one private address, drawn from the seed with the frequencies of a measured population of home LANs;
* ``v6``: ``1`` when the EXIT of the session has IPv6 on the road the session uses (``exit.v6``: an IPv6-only echo answered). It does
  not depend on the UDP verdict. The IPv6 address of the host is not declared here: it is the exit's, measured by the core and carried by the ``road`` of the proxy commands.

The same seed and the same exit give the same declaration on every machine and with or without a proxy: the engine no longer
reads the host's adapters, so a session without a proxy declares the same machine.
"""
from __future__ import annotations

import dataclasses
import ipaddress
import re
from collections import Counter

import pytest

from _exit_support import EXIT6, PREFIX6, an_exit
from invisible_core import environment
from invisible_core._fpforge import generate_profile
from invisible_core._webrtc_network import DATASET, DeclaredNetwork, network_to_declare
from invisible_core._webrtc_network import declared_network as _declared_network
from invisible_core.launch import build_launch_env

pytestmark = pytest.mark.unit

#: An exit with IPv4 only, and one with both families (3fff::/20 is the documentation range of RFC 9637, a global unicast prefix
#: the engine accepts; 2001:db8::/32 is refused by the engine and is used only where a refused prefix is wanted).
#: They are made when a test asks (``an_exit`` imports ``invisible_core._exit``, which the code before the change lacks), so that the
#: file is collected on that code.
def _ipv4_only():
    return an_exit("203.0.113.7")


def _dual_stack():
    return an_exit(EXIT6, v4="203.0.113.7", v6=EXIT6)


def declared_network(seed, exit=None):
    """The product's function with the exit most of these tests want (the product's has NO default)."""
    return _declared_network(seed, _ipv4_only() if exit is None else exit, proxy=None)

_FORM = re.compile(r"^v4=(\d+\.\d+\.\d+\.\d+);v6=([01])$")


def test_the_declaration_has_the_form_the_engine_reads():
    text = declared_network(42).env_value()
    m = _FORM.match(text)
    assert m, text
    assert ipaddress.IPv4Address(m.group(1)).is_private
    assert m.group(2) == "0"


def test_the_declaration_has_exactly_the_fields_v4_and_v6():
    """``nr_stealth_network.h`` (engine of the 74): ``v4=<IPv4>;v6=<0|1>``, exactly two fields; a ``p6`` or a third field makes the
    declaration malformed and the engine gives no host candidate at all. Pinned for an exit with IPv4 only and for a dual-stack one."""
    for exit in (_ipv4_only(), _dual_stack()):
        fields = network_to_declare(42, exit, proxy=None).split(";")
        assert [f.split("=", 1)[0] for f in fields] == ["v4", "v6"], fields
        assert fields[1] == ("v6=1" if exit.v6 else "v6=0")


def test_the_same_seed_and_the_same_exit_give_the_same_declaration_everywhere():
    """Pinned values: same seed and same exit, same bytes on every machine (the draw is a pure function of the seed; the exit
    adds the one bit). RENAMED (was "the same seed"): the declaration is a function of the seed AND of the exit."""
    seeds = (0, 1, 42, 2**31 - 1, 123456789)
    assert [declared_network(s).env_value() for s in seeds] == [
        "v4=172.21.22.218;v6=0",
        "v4=192.168.2.22;v6=0",
        "v4=192.168.1.101;v6=0",
        "v4=192.168.2.138;v6=0",
        "v4=192.168.0.110;v6=0",
    ]
    assert [declared_network(s, _dual_stack()).env_value() for s in seeds] == [
        "v4=172.21.22.218;v6=1",
        "v4=192.168.2.22;v6=1",
        "v4=192.168.1.101;v6=1",
        "v4=192.168.2.138;v6=1",
        "v4=192.168.0.110;v6=1",
    ]


def test_different_seeds_give_different_addresses():
    addresses = {declared_network(s).v4 for s in range(500)}
    assert len(addresses) > 300, len(addresses)


def test_a_host_address_is_never_the_network_or_the_gateway_or_the_broadcast():
    for seed in range(2000):
        last = int(declared_network(seed).v4.split(".")[3])
        assert 2 <= last <= 254, (seed, last)


def test_ipv6_follows_the_exit():
    """CHANGED (was "needs the exit and the relay both", and 0 for every session): ``v6`` is ``exit.v6 is not None``. A retail Firefox on a dual-stack network goes over IPv6 and a site sees it
    (measured on retail 159 and on the stock build in one network, issue 651); the relay is not part of it."""
    assert declared_network(42).v6 is False
    on = declared_network(42, _dual_stack())
    assert on.v6 is True and on.env_value().endswith(";v6=1")
    # an exit with IPv6 and no IPv4 (a proxy with an IPv6 exit only) declares IPv6 too
    assert declared_network(42, an_exit(EXIT6, v4=None, v6=EXIT6)).v6 is True
    assert on.v4 == declared_network(42).v4, "IPv6 must not move the address"


def _ipv6_only():
    return an_exit(EXIT6, v4=None, v6=EXIT6)


def test_an_exit_without_ipv4_declares_v4_none_with_both_fields():
    """The exit has no IPv4 (a proxy with an IPv6 exit only): the engine must be told, because the IPv4 literal of the DNS-over-HTTPS
    bootstrap cannot be reached from it. ``v4=none`` in the same two-field form the engine parses, never a missing field."""
    declared = declared_network(42, _ipv6_only())
    assert declared.v4 == "none" and declared.v6 is True, declared
    assert network_to_declare(42, _ipv6_only(), proxy=None) == "v4=none;v6=1"
    assert network_to_declare(7, _ipv6_only(), proxy=None) == "v4=none;v6=1", "the seed does not decide the absence of IPv4"


def test_an_exit_with_ipv4_declares_the_private_address_the_seed_draws_as_before():
    """Negative control: for the same seed an exit WITH IPv4 declares the address it always declared (pinned in
    ``test_the_same_seed_and_the_same_exit_give_the_same_declaration_everywhere``), with or without IPv6, and an exit without IPv4 does
    not move the stream of the seed: the seed gives the same address to every exit that has IPv4."""
    assert declared_network(42).env_value() == "v4=192.168.1.101;v6=0"
    assert declared_network(42, _dual_stack()).env_value() == "v4=192.168.1.101;v6=1"
    assert network_to_declare(2**31 - 1, _dual_stack(), proxy=None) == network_to_declare(2**31 - 1, _ipv4_only(), proxy=None).replace("v6=0", "v6=1")
    assert declared_network(42, _ipv6_only()).env_value() != declared_network(42).env_value()
    assert all(ipaddress.IPv4Address(declared_network(s).v4).is_private for s in range(200))


def test_an_exit_of_which_nothing_is_known_is_declared_as_before_never_as_v4_none_and_v6_0():
    """Negative control. An exit with neither family is an exit nobody measured (a launch given its zone and language measures none;
    ``Exit.v4`` is ``None`` only for an exit KNOWN to have no IPv4 when ``Exit.v6`` is there). The engine refuses ``v4=none;v6=0`` (no
    family at all) and gives no host candidate, so such a launch declares the address and ``v6=0`` it always declared."""
    unknown = an_exit(None, v4=None, v6=None)
    assert network_to_declare(42, unknown, proxy=None) == "v4=192.168.1.101;v6=0" == network_to_declare(42, _ipv4_only(), proxy=None)
    assert unknown.has_no_ipv4 is False and _ipv6_only().has_no_ipv4 is True


def test_the_udp_verdict_does_not_decide_ipv6():
    """IPv6 for DNS and HTTP is the browser's whatever the relay carries: the same exit with a relay that carries nothing
    declares the same IPv6."""
    from invisible_core._exit import UdpProbe

    dual = _dual_stack()
    relayless = dataclasses.replace(dual, udp=UdpProbe("refused"))
    assert relayless.udp_verdict == "no"
    assert declared_network(42, relayless).env_value() == declared_network(42, dual).env_value()


def test_the_exit_has_no_default():
    """A declaration is made on a measured exit: ``network_to_declare(42)`` is a ``TypeError``, not a quiet ``v6=0``."""
    with pytest.raises(TypeError):
        _declared_network(42)
    with pytest.raises(TypeError):
        network_to_declare(42)


# What the core calls the IPv6 exit a home has (``invisible_core._exit.prefix6_of``): a global unicast address, not Teredo, 6to4 nor
# documentation, and only a /64 is a prefix. The engine of the 74 takes no prefix from the core (``nr_stealth_network.h``: the
# declaration is ``v4=...;v6=...``, the address is the road's), so the table is the core's own definition, kept as the
# cases it had.   (text, is it an IPv6 exit a home has)
_HOME_EXIT_V6 = [
    ("2a01:e0a:1f2:3450::/64", True),
    ("2a01:e0a:1f2:3450::", True),
    ("fe80::/64", False),                  # not global unicast
    ("2001:db8:1::/64", False),            # documentation
    ("2001:0:53aa::/64", False),           # Teredo
    ("2002:c000:204::/64", False),         # 6to4
    ("fd12:3456::/64", False),             # unique local
    ("2a01:e0a::/48", False),              # only a /64 is a prefix
    ("10.0.0.1", False),                   # not IPv6
    ("2001:db8:1234:5678", False),         # the bare four-group form
]


@pytest.mark.parametrize("v6,accepted", _HOME_EXIT_V6)
def test_the_core_calls_an_ipv6_exit_only_one_a_home_has(v6, accepted):
    """The validator of the core is the definition of an IPv6 exit a home has: what it refuses is not declared as ``v6=1``, at the
    source, a ``ValueError``; what it accepts sets the bit, and the declaration is the two fields of the engine either way."""
    from invisible_core._exit import prefix6_of      # here, not at the top: the file is collected on the code before the change
    if not accepted:
        with pytest.raises(ValueError):
            declared_network(42, an_exit("203.0.113.7", v6=v6))
        with pytest.raises(ValueError):
            prefix6_of(v6)
        return
    text = declared_network(42, an_exit("203.0.113.7", v6=v6)).env_value()
    assert text.endswith(";v6=1") and text.count(";") == 1, text
    assert prefix6_of(v6) == "2a01:e0a:1f2:3450::/64", "one canonical form: the /64 network, written with its length"


def test_a_host_address_in_the_prefix_is_reduced_to_its_64():
    from invisible_core._exit import prefix6_of
    exit = an_exit("203.0.113.7", v6="3FFF:0000:0001:0002:1:2:3:4")
    assert exit.prefix6 == PREFIX6 == prefix6_of("3fff:0:1:2::abcd")
    assert declared_network(42, exit).env_value().endswith(";v6=1")


def test_a_declaration_built_by_hand_is_the_two_fields_and_nothing_else():
    import dataclasses

    assert [f.name for f in dataclasses.fields(DeclaredNetwork)] == ["v4", "v6"]
    assert DeclaredNetwork(v4="192.168.1.9", v6=True).env_value() == "v4=192.168.1.9;v6=1"
    assert DeclaredNetwork(v4="192.168.1.9", v6=False).env_value() == "v4=192.168.1.9;v6=0"


def test_the_frequencies_are_those_of_the_measured_population():
    """30000 seeds drawn against the dataset (``DATASET``: 1.79 million WD Cloud devices, blog.benjojo.co.uk, 2025-06-05).
    The draw is deterministic, so this does not flake; the tolerance is wide enough for a population of this size."""
    n = 30000
    blocks, slash24 = Counter(), Counter()
    for seed in range(n):
        v4 = ipaddress.IPv4Address(declared_network(seed).v4)
        for name, net in (("192.168.0.0/16", "192.168.0.0/16"), ("10.0.0.0/8", "10.0.0.0/8"), ("172.16.0.0/12", "172.16.0.0/12")):
            if v4 in ipaddress.IPv4Network(net):
                blocks[name] += 1
        slash24[".".join(str(v4).split(".")[:3])] += 1
    total = sum(DATASET["blocks"].values())
    for name, count in DATASET["blocks"].items():
        assert abs(blocks[name] / n - count / total) < 0.012, (name, blocks[name] / n, count / total)
    for third, count in DATASET["slash24_in_192_168"].items():
        share = count / total
        assert abs(slash24["192.168.%d" % third] / n - share) < 0.012, (third, slash24["192.168.%d" % third] / n, share)


def test_the_most_common_home_lan_is_the_commonest_draw():
    counts = Counter(".".join(declared_network(s).v4.split(".")[:3]) for s in range(5000))
    assert counts.most_common(1)[0][0] == "192.168.1"


def test_every_session_declares_the_network_with_or_without_a_proxy():
    """No ``proxied`` argument exists: the declaration is a function of the seed alone."""
    import inspect

    assert "proxied" not in inspect.signature(network_to_declare).parameters
    assert network_to_declare(42, _ipv4_only(), proxy=None) == declared_network(42).env_value()
    assert network_to_declare(42, _dual_stack(), proxy=None) == declared_network(42, _dual_stack()).env_value()


def test_the_core_own_direct_launch_declares_the_network(monkeypatch, tmp_path):
    """``build_launch_plan`` is a direct session (it refuses a proxy). It must carry the declaration too."""
    from invisible_core import _geo, build_launch_plan
    from invisible_core._geo import SessionGeo

    for exit in (_ipv4_only(), _dual_stack()):
        monkeypatch.setattr(_geo, "prepare_session_geo",
                            lambda tz, proxy, locale, _exit=exit, **_kw: SessionGeo("America/New_York", _exit))
        monkeypatch.delenv("STEALTHFOX_WEBRTC_NETWORK", raising=False)
        plan = build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York")
        assert plan.env["STEALTHFOX_WEBRTC_NETWORK"] == network_to_declare(42, exit, proxy=None)


def test_the_declaration_travels_in_the_environment_variable_the_registry_names():
    assert environment.WEBRTC_NETWORK == "STEALTHFOX_WEBRTC_NETWORK"
    assert environment.WEBRTC_NETWORK in environment.SETTINGS and environment.WEBRTC_NETWORK in environment.READ
    env = build_launch_env({}, network_declared="v4=192.168.1.9;v6=0", base_env={}, exit_has_no_ipv4=False)
    assert env["STEALTHFOX_WEBRTC_NETWORK"] == "v4=192.168.1.9;v6=0"


def test_a_value_the_caller_already_set_wins():
    env = build_launch_env({}, network_declared="v4=192.168.1.9;v6=0",
                           base_env={"STEALTHFOX_WEBRTC_NETWORK": "v4=10.0.0.5;v6=1"}, exit_has_no_ipv4=False)
    assert env["STEALTHFOX_WEBRTC_NETWORK"] == "v4=10.0.0.5;v6=1"


def test_an_environment_built_by_hand_without_a_declaration_has_no_variable():
    """Only a caller that composes an environment itself can leave it out; the two session builders never do."""
    assert "STEALTHFOX_WEBRTC_NETWORK" not in build_launch_env({}, base_env={}, exit_has_no_ipv4=False)


def test_the_address_is_declared_once_and_no_pref_repeats_it():
    """One declaration (``declared preferences once``): the engine reads the network from STEALTHFOX_WEBRTC_NETWORK only.
    The pref ``zoom.stealth.webrtc.host_ip`` (a second copy of the address that the engine only tested for emptiness)
    is not written any more, and no source file spells it."""
    import pathlib

    from invisible_core.prefs import translate_profile_to_prefs

    for seed in (0, 42, 987654321):
        prefs = translate_profile_to_prefs(generate_profile(seed=seed), timezone="America/New_York")
        assert not [k for k in prefs if "host_ip" in k], [k for k in prefs if "host_ip" in k]
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "invisible_core"
    spelled = [p.name for p in src.rglob("*.py") if "host_ip" in p.read_text(encoding="utf-8")]
    assert not spelled, spelled


def test_ipv6_is_one_fact_and_the_core_writes_no_pref_for_it(monkeypatch, tmp_path):
    """IPv6 is ONE fact for the whole browser: ``v6=0`` means no IPv6 for ICE and no IPv6 connection for DNS answers and HTTP (and ``v6=1`` is the exit's, never a constant). The ENGINE reads the
    fact per context (``StealthExitFamily.cpp``: this declaration, or ``setContextProxy.v6`` for a context with a proxy of its own),
    so there is no ``network.dns.disableIPv6`` and the core writes NO pref (nor any launch-plan key) that mentions ``disableIPv6``. Pinned for the proxied and the direct session, in the
    prefs the core composes, in the user.js the plan writes, in its argv and environment, and in every pref key the
    source spells."""
    import pathlib

    from invisible_core import _geo, build_launch_plan, configure_proxy
    from invisible_core._geo import SessionGeo
    from invisible_core.prefs import compose_session_prefs, translate_profile_to_prefs

    profile = generate_profile(seed=42)
    keys = set(translate_profile_to_prefs(profile, timezone="America/New_York"))
    for proxy in (None, {"server": "socks5://203.0.113.9:1080"}, {"server": "http://203.0.113.9:8080"}):
        keys |= set(compose_session_prefs(profile, timezone="America/New_York", proxy=proxy, survive_hard_kill=True).prefs)
        extra = {}
        configure_proxy(proxy, extra)
        keys |= set(extra)
    monkeypatch.setattr(_geo, "prepare_session_geo", lambda tz, proxy, locale, **_kw: SessionGeo("America/New_York", _ipv4_only()))
    plan = build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York")
    assert [k for k in keys if "disableipv6" in k.lower()] == []
    assert not [k for k, v in plan.env.items() if "disableipv6" in (k + v).lower()], plan.env
    assert not [a for a in plan.argv[:-1] if "disableipv6" in a.lower()], plan.argv
    assert "disableIPv6" not in (tmp_path / "user.js").read_text(encoding="utf-8")
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "invisible_core"
    spelled = [p.name for p in src.rglob("*.py") if re.search(r"""["'][^"'\n]*disableIPv6[^"'\n]*["']""", p.read_text(encoding="utf-8"))]
    assert not spelled, spelled


def test_a_dataclass_is_returned():
    d = declared_network(1)
    assert isinstance(d, DeclaredNetwork) and isinstance(d.v6, bool)
