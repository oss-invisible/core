"""The host network a session declares to the engine, with or without a proxy: one adapter, one private IPv4 address, one bit for IPv6.

WHY. The engine used to read the machine's interface list (``GetAdaptersAddresses``, netlink) and gather
every address it found. A page cannot read those addresses (the host candidates are ``<uuid>.local`` names), but it counts
the names and reads their ranks, so the number of adapters and the presence of IPv6 described the machine under the
browser, not the persona: three names on a PC with Hyper-V, one in a container. A retail Firefox on a given Windows machine
shows what THAT machine has; a persona must show what its declared machine has, on every host. The declaration is one
environment variable, ``STEALTHFOX_WEBRTC_NETWORK``, ``v4=<private address|none>;v6=<0|1>``, EXACTLY two fields, read by the engine at
the three points where it asked the host (design: ``invisible_WebRTC/notes/declared-interfaces-design.md``). The engine reads
it (``nr_stealth_network.cpp``): a missing or malformed variable, a ``p6`` or a third field included, gives NO host candidate at
all, IPv4 included, so what the core writes must be exactly what that parser accepts: no field beyond these two.

THE IPv6 ADDRESS OF THE HOST IS NOT A FIELD OF THIS DECLARATION. With ``v6=1`` the engine puts a placeholder in the interface list and
replaces it with the IPv6 address of the exit that the core measured (:attr:`invisible_core._exit.Exit.v6`), which the ``road`` of the
proxy commands carries as ``exit.v6`` (the address, or ``None`` when the exit has none), with or without UDP. A home host's temporary
IPv6 address IS the address of its exit, so this is what a retail Windows PC has, and the core draws nothing for it. The engine still
asks once per exit for a STUN binding, from the servers the core writes in the pref ``stealthfox.network.exit_stun_servers``
(:data:`invisible_core.prefs.EXIT_STUN_SERVERS_PREF`, the list of the UDP measurement, :mod:`invisible_core._udp_exit`); the answer is
not the host address. The exit of a context that has a proxy of its own is told to the engine with ``Browser.setContextProxy`` (its
``road``: ``exit.v6`` is the IPv6 address of the exit of that context, or ``None`` when it has none; ``Exit.families`` reads the family from it).

IPv6 IS ONE FACT FOR THE WHOLE BROWSER, AND IT IS THE EXIT'S. ``v6=1`` means the exit of the session has IPv6 on the road the
session uses: an echo that answers over IPv6 only answered, measured once with the rest of the exit
(:class:`invisible_core._exit.Exit`, :func:`invisible_core._geo.measure_exit`). It does not depend on the UDP verdict. The ENGINE reads the fact per context (``netwerk/base/StealthExitFamily.cpp``):
this declaration for a context with no proxy of its own, the ``road`` of ``Browser.setContextProxy`` (``exit.v6``, the address or ``None``) for one with a proxy of its own. With
``v6=0`` DNS asks what a retail Firefox asks (A, AAAA and HTTPS), with no family forced, and the fact applies at the connection: a TCP
or UDP connection (HTTP/3 included) to an IPv6 address fails at once and locally, as on a Windows with no IPv6 route, behind a SOCKS
proxy too (where the error is that of a proxy refusing the destination), and the browser tries the next address; the CONNECT of a
tunnel behind an HTTP or HTTPS proxy names an address of a family the exit has. ICE follows the same fact. There
is no ``network.dns.disableIPv6``, so the core writes NO pref for it (a test pins that no pref or launch-plan key of the core
mentions ``disableIPv6``). A retail Firefox on a dual-stack network goes over IPv6 and a site sees the family of the request,
so a persona declared without IPv6 behind a dual-stack exit is a difference a page can read; following the exit is consistent
by construction, with a proxy and without one.

WHAT IS DECLARED.

* ``v4``: one private address, drawn from the seed (:func:`declared_network`) with the frequencies of a measured population
  of home LANs (:data:`DATASET`). It is invisible to a page that has no camera or microphone permission (the host
  candidates are mDNS names, the srflx ``raddr`` is ``0.0.0.0``, and ``getStats`` shows no resolved address); with the
  permission granted Firefox stops obfuscating and the address is what the page reads, so it is drawn like a real one.
* ``v4=none``: the literal ``none`` instead of the address when the exit is KNOWN to have no IPv4 (``Exit.has_no_ipv4``: an
  exit with IPv6 only, behind a proxy) AND the UDP of WebRTC leaves from that exit (no proxy, or a SOCKS5 proxy whose relay was
  measured ``coherent``: :func:`invisible_core._udp_exit.webrtc_udp_leaves_by_the_exit`): the adapter a session declares is what
  its ICE can reach, and from such an exit no IPv4 address is reachable. Behind any other proxy WebRTC sends no UDP at all and the
  declared adapter keeps its private address. The address is drawn from the seed all the same, so the stream of the seed does not
  depend on the exit or on the road. An exit of which nothing is known (neither family) is not an exit without IPv4: it keeps the
  address and ``v6=0`` (the engine refuses ``v4=none;v6=0``, no family at all, and a launch that was given its zone and language
  measures no exit).
* THE ABSENCE OF IPv4 OF THE EXIT IS A SECOND FACT, with its own variable: ``STEALTHFOX_EXIT_HAS_NO_IPV4=1``
  (:data:`invisible_core.environment.EXIT_HAS_NO_IPV4`, written by ``launch.build_launch_env`` from ``Exit.has_no_ipv4`` alone).
  It says that TCP from the exit cannot reach an IPv4 literal, which the DNS-over-HTTPS bootstrap needs to know whatever the
  road of WebRTC's UDP is. Whenever it is ``1`` the declaration says ``v6=1`` (an exit without IPv4 has IPv6 by definition), so
  an exit with no family at all never carries it.
* ``v6``: ``1`` when ``Exit.v6`` is there, ``0`` otherwise. Nothing else in this declaration: no prefix, no address (the address travels on the ``road``).

EVERY session declares, proxied or not. The engine no longer reads the host's adapters at all (a build without the
declaration gives no host candidates), so the same declaration describes a direct session too: a persona is the same
machine with and without a proxy, and nothing about the network depends on the host under the browser.

The same fact has a second face: the machine a session declares always has an IPv4 adapter (``v4=`` above), so a direct session
on an exit that has IPv6 and NO IPv4 is not supported. The core refuses that launch (``GeoTimezoneError``,
``kind="ipv6_only_no_proxy"``: "an IPv6-only host without a proxy is not supported"; use a proxy or a network with IPv4), naming
the IPv4 echoes of the measurement that failed. The refusal is read from the same exit (:func:`invisible_core._geo.refusal_of`):
a direct session whose exit has ``v6`` and no ``v4``. With a proxy the exit is the proxy's and the session is supported.

⛔ THE DATASET IS NOT THE POPULATION OF WINDOWS PCs. It is 1.79 million WD Cloud network drives (a NAS), read by
https://blog.benjojo.co.uk/post/picking-unused-rfc1918-ip-space (2025-06-05), the only public count of private LAN
addresses found with real numbers. It skews to Europe (the FritzBox default is 13% of it) and to people who own a NAS. The
sources that rank router defaults without counts (busuk.org, speedguide.net) agree on the first three. What the dataset
does not give is assumed uniform and said so below: the /24s of 10/8 and 172.16/12, the third octet of the 192.168/16 tail,
the host octet. Revisit when a better count exists; the e2e window of the engine tests does not depend on any of it.
"""
from __future__ import annotations

import ipaddress
import random
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from ._exit import Exit, prefix6_of
from ._udp_exit import webrtc_udp_leaves_by_the_exit
from .seedmix import sub_seed

#: The counts, from the post above. ``blocks``: devices by RFC 1918 block. ``slash24_in_192_168``: the 13 most used /24s of
#: 192.168/16 by third octet (192.168.<n>.0/24); the rest of the block is the tail. Counts are of DEVICES, not of homes.
DATASET: Dict[str, Dict] = {
    "blocks": {"192.168.0.0/16": 1_602_092, "10.0.0.0/8": 149_901, "172.16.0.0/12": 22_132},
    "slash24_in_192_168": {1: 647_220, 0: 280_952, 178: 229_398, 2: 98_341, 68: 36_555, 50: 33_942, 100: 26_695,
                           4: 24_834, 86: 24_736, 10: 20_381, 3: 14_311, 8: 13_554, 188: 11_000},
}

_TAG = "webrtc-network"

#: The ``v4`` of a declaration for an exit with no IPv4: the literal the engine parses as "no IPv4 adapter".
NO_IPV4 = "none"

@dataclass(frozen=True)
class DeclaredNetwork:
    """One adapter with one private IPv4 address (``none`` for an exit without IPv4, :data:`NO_IPV4`) and, or not, a global IPv6
    address (the bit; the address is the exit's, measured by the core and carried by the ``road`` of the proxy commands)."""

    v4: str
    v6: bool

    def env_value(self) -> str:
        """The value of ``STEALTHFOX_WEBRTC_NETWORK``: exactly ``v4=<address|none>;v6=<0|1>``."""
        return "v4=%s;v6=%d" % (self.v4, 1 if self.v6 else 0)


def _weighted(rng: random.Random, weights) -> object:
    """One key of ``weights`` (``[(key, count)]``), chosen with probability count/total."""
    total = sum(count for _, count in weights)
    pick = rng.randrange(total)
    for key, count in weights:
        if pick < count:
            return key
        pick -= count
    raise AssertionError("unreachable")


def _address(rng: random.Random) -> str:
    blocks = list(DATASET["blocks"].items())
    block = _weighted(rng, blocks)
    if block == "192.168.0.0/16":
        listed = DATASET["slash24_in_192_168"]
        tail = DATASET["blocks"][block] - sum(listed.values())
        choices = list(listed.items()) + [(None, tail)]
        third = _weighted(rng, choices)
        if third is None:
            # the rest of the block: no counts, so uniform over the third octets the table did not name
            third = rng.choice([n for n in range(256) if n not in listed])
        prefix = (192, 168, third)
    elif block == "10.0.0.0/8":
        prefix = (10, rng.randrange(256), rng.randrange(256))   # no /24 counts for 10/8: uniform
    else:
        prefix = (172, rng.randrange(16, 32), rng.randrange(256))  # nor for 172.16/12: uniform
    host = rng.randrange(2, 255)  # .1 is the gateway, .0 the network, .255 the broadcast; no counts: uniform
    return str(ipaddress.IPv4Address(".".join(str(o) for o in prefix + (host,))))


def declared_network(seed: int, exit: Exit, *, proxy: Optional[Mapping[str, Any]]) -> DeclaredNetwork:
    """The network of the persona ``seed`` names, on the exit the session measured and the road it leaves by. A pure function of
    the three: ``v6`` is ``exit.families.v6`` (the same birth of the families as the road of the proxy commands), and ``v4`` is the private address the seed draws, or :data:`NO_IPV4`
    (``none``) when BOTH the exit is known to have no IPv4 (:attr:`Exit.has_no_ipv4`: it has IPv6 and no IPv4) AND the UDP of
    WebRTC leaves from that exit (:func:`invisible_core._udp_exit.webrtc_udp_leaves_by_the_exit`: no proxy, or a SOCKS5 proxy whose
    relay was measured ``coherent``). Behind any other proxy WebRTC sends no UDP at all, the adapter the engine lists is the persona's
    own and keeps its address: the absence of IPv4 of the exit is told to the engine by its own variable
    (``environment.EXIT_HAS_NO_IPV4``), which the DNS-over-HTTPS bootstrap reads, never by this field. The address is drawn from the
    seed either way, so the stream of the seed is the same for every exit and every road. An exit of which nothing is known
    (neither family: a launch that was given its zone and language measures none) keeps the address and ``v6=0``, as it always
    did: ``v4=none;v6=0`` is no network and the engine refuses it. ``exit`` and ``proxy`` have no default (``proxy=None`` is a
    direct launch, said by name): a caller that has not measured an exit, or has not said the road, has not got a declaration to
    make."""
    rng = random.Random(sub_seed(seed, _TAG))
    v6 = exit.families.v6
    if v6:
        # The bit is 1 only for an address the core calls an IPv6 exit (the measurement already keeps others out of ``Exit.v6``;
        # an exit made by hand with one the validator refuses is refused here, a ``ValueError``, not declared).
        prefix6_of(exit.v6)
    address = _address(rng)
    no_ipv4 = exit.has_no_ipv4 and webrtc_udp_leaves_by_the_exit(proxy, exit)
    return DeclaredNetwork(v4=NO_IPV4 if no_ipv4 else address, v6=v6)


def network_to_declare(seed: int, exit: Exit, *, proxy: Optional[Mapping[str, Any]]) -> str:
    """THE ONE PLACE where the question "what network does this session declare" is answered, as the value for
    ``STEALTHFOX_WEBRTC_NETWORK``. Every session declares. ``proxy`` is the proxy the session launches with (``None``: a direct
    launch). The two env builders (the core's ``build_launch_plan`` and the wrapper's ``_session.build_env``) call it rather than
    recomputing it."""
    return declared_network(seed, exit, proxy=proxy).env_value()
