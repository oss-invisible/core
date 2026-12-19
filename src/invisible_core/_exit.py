"""The exit of a session, as ONE fact: the addresses a site sees it from, and what the UDP relay of its proxy carries.

ONE FACT, MEASURED ONCE. The exit of a session is one question with one answer, measured by
:func:`invisible_core._geo.measure_exit` on the road the session will really use, and every consumer reads it: the declared
network (``v6``), the zone, the language and the position (``seen``), the proxy declaration (the UDP verdict) and the
refusal of an IPv6-only host. A second measurement of the same exit could disagree with the first, and a page sees a
disagreement.

THE FIELDS (the six facts have no default: a caller says what it knows, and what it does not know it says as ``None`` or as
``unmeasured``; ``forms`` and ``stable`` are keyword-only and declared before the two diagnoses, so no construction can bind them to
the wrong place; the two diagnoses, ``seen_error`` and ``v4_failed``, are not facts: ``seen_error`` is required, as it always was, and
``v4_failed`` keeps its default).

``seen``  the address a site sees: derived from the two families, IPv6 when the exit has it, as the browser connects
          (``_geo._seen_of``: a direct session and every proxy); no dual-stack echo is asked. Zone, language and position come
          from it.
``v4``    the address an echo that answers over IPv4 ONLY reports; ``None`` when the exit has no IPv4.
``v6``    the address an echo that answers over IPv6 ONLY reports, when it is a global unicast address the core accepts
          as the network of a home (:func:`prefix6_of`); ``None`` when the exit has no IPv6 or the answer is not one.
``udp``   what the relay of a SOCKS5 proxy carried, per family (:class:`UdpProbe`); ``None`` when the road has no UDP relay, or when
          no STUN server was asked (``measure_exit(proxy, ())``: the measurement that only compares addresses, as the
          periodic check of a session does, opens no exchange).
``seen_error``  why ``seen`` is missing (a ``GeoTimezoneError`` carrying one attempt per endpoint), else ``None``; not
          part of the comparison or the repr.
``v4_failed``  the attempts of the IPv4 echoes that failed in THIS measurement (``_geo._Attempt``: URL, class, reason), in the order
          they were made; empty when ``v4`` answered or none was tried. It is what the refusal of an exit with no IPv4 names, so the
          refusal says what this measurement saw and asks nothing again; like ``seen_error`` it is not part of the comparison or the repr.

``forms``   which FORMS of destination the proxy tunnels to (:class:`Forms`): ``name`` (a host name), ``address`` (an IP address) and
          ``port_80`` (a tunnel to port 80, the plain-text port), each ``accepted``, ``refused`` or ``unmeasured``. A direct session has
          no proxy that refuses anything: all three are ``accepted``. There is no default.
``stable``  whether the exit is the same network from one connection to the next: ``True`` when at least one family answered twice
          and every answer of a family named the same network (:func:`network_identity`), ``False`` when two answers of one family
          named different networks (a proxy that gives another exit to every connection), ``None`` when nothing was asked twice.

``prefix6``, ``udp_verdict``, ``line``, ``udp_road`` and ``families`` are DERIVED from those, never stored: a second copy is a second truth.

THE WIRE FORM (:meth:`Exit.to_wire`, :meth:`Exit.from_wire`): the six facts as a plain dict of strings, booleans and ``None`` (JSON-safe), so
the exit the launch measured can be handed whole to the browser that is served and kept there as the exit of the launch's proxy.
The two diagnoses do not travel. ``from_wire`` accepts exactly that form and refuses any other with ``ValueError``: it never guesses.

THE ROAD ON THE PIPE (:meth:`Exit.to_road`): what the engine is told of the exit of a session, in the one field ``road`` of
``Browser.setBrowserProxy``, ``Browser.setContextProxy`` and ``Browser.setNoBrowserProxy``: the three ``forms`` and the ``exit``
(``v4`` from :attr:`Exit.families`, ``v6`` the IPv6 address of the exit the core measured or ``None`` when it has none, and ``udp``). This core speaks only to an engine that knows ``road``; an engine that
does not declare it refuses these commands. An exit nobody measured is :meth:`Exit.unmeasured`,
born there and nowhere else.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Mapping, NamedTuple, Optional, Tuple

if TYPE_CHECKING:  # annotation only: it is not imported at run time, so there is no import cycle with ``_proxy``
    from ._proxy import Road

#: The final values of the UDP verdict (``_proxy.UDP_EXIT_VALUES``; the proxy commands carry the road of the exit, :meth:`Exit.to_road`).
COHERENT = "coherent"
NO = "no"
UNMEASURED = "unmeasured"

#: The values of one form of destination (:class:`Forms`). ``UNMEASURED`` is the one of the UDP verdict too: the same word, "nothing
#: was learned".
ACCEPTED = "accepted"
REFUSED = "refused"
FORM_VALUES = (ACCEPTED, REFUSED, UNMEASURED)

#: What the core does not call the network of a home inside global unicast space: Teredo, 6to4 and the documentation range.
_NOT_A_HOME_PREFIX = tuple(ipaddress.IPv6Network(n) for n in ("2001::/32", "2002::/16", "2001:db8::/32"))
_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")


def prefix6_of(text: str) -> str:
    """The /64 named by ``text`` in the form ``<prefix>::/64``, or a ``ValueError``.

    The core's definition of an IPv6 exit a home has: a global unicast IPv6 address that is not Teredo, 6to4 or of the
    documentation range. What it accepts is what the core may call an IPv6 exit (``Exit.v6``, the ``v6`` bit of the declared
    network); the /64 it returns is the identity of the exit's network that the wrapper's check of the exit compares
    (:func:`network_identity`). The engine takes no prefix from the core: the host address it uses is the exit's, carried whole by the road (``exit.v6``)."""
    address, slash, length = text.partition("/")
    if "%" in address or (slash and length != "64"):
        raise ValueError("the exit prefix %r is not an IPv6 address or a /64 of one" % (text,))
    try:
        network = ipaddress.IPv6Network((ipaddress.IPv6Address(address), 64), strict=False)
    except ValueError:
        raise ValueError("the exit prefix %r is not an IPv6 address or a /64 of one" % (text,)) from None
    if not network.subnet_of(_GLOBAL_UNICAST) or any(network.overlaps(n) for n in _NOT_A_HOME_PREFIX):
        raise ValueError("the exit prefix %r is not a global unicast /64 a home could have" % (text,))
    return "%s/64" % network.network_address


def network_identity(address: str) -> str:
    """The stable identity of the network an exit address belongs to: the IPv4 address as it is, and for an IPv6 address its /64
    (``<prefix>::/64``). The low 64 bits of an IPv6 address are a temporary identifier (RFC 4941) or the rotation of a proxy
    inside its prefix, so whoever keys a choice on the exit (the language build, the check of the exit) keys it on this, and a
    session that comes back from the same network is the same. The ONE place of the rule."""
    parsed = ipaddress.ip_address(address.strip())
    if parsed.version == 6:
        return "%s/64" % ipaddress.IPv6Network((parsed, 64), strict=False).network_address
    return parsed.compressed


#: The outcomes of a UDP exchange (:class:`UdpProbe`).
UDP_OUTCOMES = ("mapped", "refused", "silent", "closed", "error")


class UdpProbe(NamedTuple):
    """What the UDP exchange through a relay saw, before it is compared with the exit.

    ``outcome``: ``mapped`` (at least one response; ``v4`` and ``v6`` are the mapped address of each family that answered,
    ``None`` for a family that did not), ``refused`` (ASSOCIATE or the method refused), ``silent`` (the end of the schedule
    came with no response), ``closed`` (the proxy closed the control connection: the association is over) or ``error``."""

    outcome: str
    v4: Optional[str] = None
    v6: Optional[str] = None


def _same(seen: Optional[str], expected: Optional[str]) -> bool:
    """Whether what the relay reported for one family is what the exit has for it: both absent, or the same address after
    normalisation. An address that is there on one side only is a difference."""
    if seen is None or expected is None:
        return seen is None and expected is None
    try:
        return ipaddress.ip_address(seen.strip()) == ipaddress.ip_address(expected.strip())
    except ValueError:
        return False


def udp_verdict_of(udp: Optional[UdpProbe], v4: Optional[str], v6: Optional[str]) -> Optional[str]:
    """What a probe means for an exit with ``v4`` and ``v6``: ``coherent`` ONLY when the relay carries every family the exit
    has with the same address, carries none the exit lacks, and carries at least one; ``no`` for a refusal or any other
    address; ``unmeasured`` for a silence, a closed connection or an error (the engine acts on ``coherent`` alone, so
    ``unmeasured`` is ``no`` to it and the value stays for the report); ``None`` when the road has no relay."""
    if udp is None:
        return None
    if udp.outcome == "refused":
        return NO
    if udp.outcome != "mapped" or (udp.v4 is None and udp.v6 is None):
        return UNMEASURED
    if v4 is None and v6 is None:
        return UNMEASURED     # the exit is not known: nothing to compare with
    return COHERENT if _same(udp.v4, v4) and _same(udp.v6, v6) else NO


class Forms(NamedTuple):
    """Which forms of destination the proxy of a session tunnels to: ``name`` (``CONNECT host:443``, a SOCKS5 destination of type 3),
    ``address`` (an IP address: a destination of type 1 or 4, ``CONNECT 192.0.2.1:443``) and ``port_80`` (a tunnel to the plain-text
    port). Each is one of :data:`FORM_VALUES`."""

    name: str
    address: str
    port_80: str


class Families(NamedTuple):
    """The address families the exit of a session has, as the engine and the declared network both read them. NEVER both false."""

    v4: bool
    v6: bool


@dataclass(frozen=True)
class Exit:
    """Where a session leaves from, measured on its own road. See the module docstring."""

    seen: Optional[str]
    v4: Optional[str]
    v6: Optional[str]
    #: What the relay carried (:class:`UdpProbe`). ``None``: the road has no relay, or no STUN server was asked (``measure_exit(proxy, ())``).
    udp: Optional[UdpProbe]
    #: Which forms of destination the proxy tunnels to (:class:`Forms`): part of the fact. No default and keyword-only: a construction
    #: that forgets it fails with a ``TypeError``, and it can never be bound to the wrong place.
    forms: Forms = field(kw_only=True)
    #: Whether the exit is the same network from one connection to the next (see the module docstring): part of the fact. No default
    #: and keyword-only, like ``forms``.
    stable: Optional[bool] = field(kw_only=True)
    seen_error: Optional[BaseException] = field(compare=False, repr=False)
    #: The failed attempts of the IPv4 echoes (see the module docstring); a diagnosis, never part of the fact.
    v4_failed: "Tuple[Any, ...]" = field(default=(), compare=False, repr=False)

    @property
    def line(self) -> Optional[str]:
        """The line of the exit by the families it has: ``"C1"`` IPv4 only, ``"C2"`` both, ``"C3"`` IPv6 only, ``None`` with neither.
        DERIVED, never stored."""
        if self.v4 is not None:
            return "C2" if self.v6 is not None else "C1"
        return "C3" if self.v6 is not None else None

    @property
    def udp_road(self) -> str:
        """``"whole"`` exactly when the relay carries what the exit has (``udp_verdict == "coherent"``), else ``"none"`` (the line C4).
        DERIVED, never stored."""
        return "whole" if self.udp_verdict == COHERENT else "none"

    @property
    def has_no_ipv4(self) -> bool:
        """Whether the exit is KNOWN to have no IPv4: it has IPv6 and the IPv4-only echoes found no address. An exit of which nothing
        is known (neither family, as a launch that was given its zone and language measures none) is not that: it is declared as it
        always was, with an IPv4 adapter. DERIVED, never stored."""
        return self.v4 is None and self.v6 is not None

    @property
    def families(self) -> Families:
        """The families of the exit: the ONE source of them, for the declaration of the network (``_webrtc_network.declared_network``)
        and for the road on the pipe (:meth:`to_road`). ``v4`` is :attr:`has_no_ipv4` negated and ``v6`` is whether the exit has
        IPv6, so an exit of which nothing is known is (v4 yes, v6 no), the default line of a home, and the two are never both false.
        DERIVED, never stored."""
        return Families(v4=not self.has_no_ipv4, v6=self.v6 is not None)

    @property
    def prefix6(self) -> str:
        """The /64 of ``v6`` in the form ``<prefix>::/64``, the identity of the exit's IPv6 network; empty without IPv6."""
        return prefix6_of(self.v6) if self.v6 else ""

    @property
    def seen_identity(self) -> Optional[str]:
        """:func:`network_identity` of ``seen``; ``None`` without ``seen``."""
        return network_identity(self.seen) if self.seen is not None else None

    @property
    def udp_verdict(self) -> Optional[str]:
        """``coherent``, ``no``, ``unmeasured``, or ``None`` when the road has no UDP relay (:func:`udp_verdict_of`)."""
        return udp_verdict_of(self.udp, self.v4, self.v6)

    def to_wire(self) -> "dict[str, Any]":
        """The six facts as a plain dict: ``seen``, ``v4``, ``v6`` (an address or ``None``), ``udp`` (``{"outcome", "v4", "v6"}`` or
        ``None``), ``forms`` (``{"name", "address", "port_80"}``) and ``stable`` (a bool or ``None``). ``seen_error`` and ``v4_failed``
        are diagnoses of this measurement and do not travel."""
        udp = None if self.udp is None else {"outcome": self.udp.outcome, "v4": self.udp.v4, "v6": self.udp.v6}
        forms = {"name": self.forms.name, "address": self.forms.address, "port_80": self.forms.port_80}
        return {"seen": self.seen, "v4": self.v4, "v6": self.v6, "udp": udp, "forms": forms, "stable": self.stable}

    def to_road(self, road: "Road") -> "dict[str, Any]":
        """The ``road`` of the three proxy commands: ``{"forms": {"name", "address", "port_80"}, "exit": {"v4", "v6", "udp"}}``.

        ``forms`` are this exit's. ``exit.v4`` is :attr:`families`' ``v4``. ``exit.v6`` is :attr:`v6`, the IPv6 address the core measured
        (a string), or ``None`` when the exit has no IPv6: the family is read from it, there is no second field for it. ``exit.udp`` says what the road of the datagrams
        the browser sends does: ``whole`` carries them (the direct line, where the engine lets them go, and a SOCKS5 relay measured
        coherent with the exit), ``none`` carries none (a proxy without a coherent relay). It does not say that the UDP was measured.
        ``road`` is the :class:`invisible_core._proxy.Road` of the session (``road_of(endpoint)``, ``ROADS[None]`` for the direct line):
        the direct line is ``whole``, and behind a proxy ``whole`` wants a road with a UDP relay (SOCKS5) AND a coherent verdict
        (:attr:`udp_road`), anything else is ``none``. It is the rule ``udpFlagFor`` of the engine applies (a socks proxy and ``whole``),
        written once, here, and read by the declaration of the WebRTC network too.

        ``ValueError`` only for a form that is not a string of :data:`FORM_VALUES`. Which forms the engine accepts is the engine's to
        judge, and the families cannot both be false (:attr:`families`), so nothing else is refused here."""
        for key, value in zip(Forms._fields, self.forms):
            if not isinstance(value, str) or value not in FORM_VALUES:
                raise ValueError("the form %s of the exit is %r, none of %s" % (key, value, ", ".join(FORM_VALUES)))
        families = self.families
        udp = "whole" if road.scheme is None or (road.udp_relay and self.udp_road == "whole") else "none"
        return {"forms": {"name": self.forms.name, "address": self.forms.address, "port_80": self.forms.port_80},
                "exit": {"v4": families.v4, "v6": self.v6, "udp": udp}}

    @classmethod
    def unmeasured(cls, *, proxied: bool) -> "Exit":
        """The exit that is missing altogether: nobody measured it (a launch that composed no session). BORN HERE AND NOWHERE ELSE, and
        never a default of a parameter: only a caller that has no exit asks for it. No address, no UDP probe, no diagnosis, ``stable``
        unknown. Its forms are ``accepted`` without a proxy (no proxy refuses anything) and ``unmeasured`` behind one (nothing was
        asked of it); its families are (v4 yes, v6 no, so ``exit.v6`` of its road is ``None``) and its UDP road ``whole`` without a proxy, ``none`` behind one."""
        form = UNMEASURED if proxied else ACCEPTED
        return cls(None, None, None, None, forms=Forms(form, form, form), stable=None, seen_error=None)

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> "Exit":
        """The :class:`Exit` that :meth:`to_wire` wrote, with no diagnosis (``seen_error`` is ``None``, ``v4_failed`` empty). Any other
        form is a ``ValueError``: a missing or an extra key, an ``outcome`` that is not one of :data:`UDP_OUTCOMES`, an address that is
        not an IP address (or is of the other family for ``v4`` and ``v6``), a form that is none of :data:`FORM_VALUES`, a ``stable``
        that is not a bool or ``None``, a value that is not a string. Nothing is guessed."""
        if not isinstance(data, Mapping):
            raise ValueError("the wire form of an exit is a mapping, not %s" % type(data).__name__)
        _keys(data, ("seen", "v4", "v6", "udp", "forms", "stable"), "exit")
        forms = data["forms"]
        if not isinstance(forms, Mapping):
            raise ValueError("the forms of an exit on the wire are a mapping, not %s" % type(forms).__name__)
        _keys(forms, ("name", "address", "port_80"), "forms")
        for key in ("name", "address", "port_80"):
            if not isinstance(forms[key], str) or forms[key] not in FORM_VALUES:
                raise ValueError("the form %s on the wire is %r, none of %s" % (key, forms[key], ", ".join(FORM_VALUES)))
        stable = data["stable"]
        if stable is not None and not isinstance(stable, bool):
            raise ValueError("the stable of an exit on the wire is a bool or None, not %s" % type(stable).__name__)
        udp = data["udp"]
        probe = None
        if udp is not None:
            if not isinstance(udp, Mapping):
                raise ValueError("the udp of an exit on the wire is a mapping or None, not %s" % type(udp).__name__)
            _keys(udp, ("outcome", "v4", "v6"), "udp")
            if udp["outcome"] not in UDP_OUTCOMES:
                raise ValueError("the udp outcome %r on the wire is none of %s" % (udp["outcome"], ", ".join(UDP_OUTCOMES)))
            probe = UdpProbe(udp["outcome"], _address(udp["v4"], 4, "udp v4"), _address(udp["v6"], 6, "udp v6"))
        return cls(_address(data["seen"], None, "seen"), _address(data["v4"], 4, "v4"), _address(data["v6"], 6, "v6"), probe, None,
                   forms=Forms(forms["name"], forms["address"], forms["port_80"]), stable=stable)


def _keys(data: Mapping[str, Any], expected: "Tuple[str, ...]", what: str) -> None:
    """``data`` has exactly the keys ``expected``."""
    missing = [k for k in expected if k not in data]
    extra = sorted(str(k) for k in data if k not in expected)
    if missing or extra:
        raise ValueError("the wire form of %s has keys %s: missing %s, unexpected %s" % (what, sorted(map(str, data)), missing, extra))


def _address(value: Any, version: Optional[int], what: str) -> Optional[str]:
    """``value`` when it is an IP address as text (of ``version`` when one is given), ``None`` when it is ``None``; else ValueError."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("%s on the wire is an address as text or None, not %s" % (what, type(value).__name__))
    try:
        parsed = ipaddress.ip_address(value)
    except ValueError:
        raise ValueError("%s on the wire is not an IP address: %r" % (what, value)) from None
    if version is not None and parsed.version != version:
        raise ValueError("%s on the wire is not an IPv%d address: %r" % (what, version, value))
    return value
