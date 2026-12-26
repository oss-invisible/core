"""The network of every session: WebRTC, the proxy, names, TLS (core-11, core-12, core-19)."""
from __future__ import annotations

from typing import NamedTuple

from .._fpforge.declare import fixed

_WEBRTC = "a retail Firefox behind a NAT; the network is declared by _webrtc_network (core-12)"
_PROXY = "one proxy endpoint and no road around it (core-11)"
_DOH = "the DoH provider of the core (core-19)"
_TLS = "the ClientHello of retail Firefox (JA3/JA4 measured on tls.peet.ws)"
_PREFETCH = "the DNS times of a retail Firefox connected directly (nsHttpChannel.cpp)"
_CONTEXT = "the browser loads no page outside its context (PageThumbs._prefEnabled)"


class Rollout(NamedTuple):
    """A Mozilla rollout that sets ``pref`` to ``value`` on the whole of a release channel: the state a user browses in.

    ``buckets`` is the share out of 10000 and ``targeting`` the record's own filter; only a rollout to everybody (10000,
    channel and version the only filters) is declared. ``read_for`` is the Firefox version the record was read for:
    the engine of another version is red until the record is read again (a rollout ends, or becomes the default).
    """

    slug: str
    pref: str
    value: bool
    buckets: int
    targeting: str
    published: str
    read_on: str
    read_for: str

    @property
    def url(self) -> str:
        return ("https://firefox.settings.services.mozilla.com/v1/buckets/main/collections/"
                "nimbus-desktop-experiments/records/%s" % self.slug)


#: A profile of ours is always new, and a new profile takes a rollout a few seconds after start: declared here, the pref is
#: born with the browser, as a user who has started Firefox before has it.
ROLLOUTS = (
    Rollout("happy-eyeballs-release-rollout", "network.http.happy_eyeballs_enabled", True, 10000,
            "release channel, Firefox 157 or later", "2026-09-28", "2026-12-23", "159.0"),
    Rollout("compression-dictionaries-rollout-153-release", "network.http.dictionaries.enable", True, 10000,
            "aurora, beta and release channels, Firefox 153 or later", "2026-07-22", "2026-12-23", "159.0"),
)

BASELINE = (
    # WebRTC on, the host candidate hidden behind an mDNS name as in retail. UDP and the srflx are the engine's, over the
    # proxy's UDP layer; the core declares neither.
    fixed("media.peerconnection.enabled", True, source=_WEBRTC),
    fixed("media.peerconnection.ice.no_host", False, source=_WEBRTC),
    fixed("media.peerconnection.ice.default_address_only", False, source=_WEBRTC),
    fixed("media.peerconnection.ice.obfuscate_host_addresses", True, source=_WEBRTC),
    fixed("media.peerconnection.ice.proxy_only", False, source=_WEBRTC),
    fixed("media.peerconnection.ice.relay_only", False, source=_WEBRTC),
    fixed("media.peerconnection.use_document_iceservers", True, source=_WEBRTC),
    # Parental controls are declared off by the engine's service; upstream still reads this cached copy once at start-up,
    # so a profile that cached `true` would resolve names with the system resolver.
    fixed("network.proxy.failover_direct", False, source=_PROXY),
    fixed("network.parental_controls_cached_state", False, source=_PROXY),
    # The PROVIDER is declared here, the STATE is the engine's: Juggler never writes `network.trr.mode`, and only a context
    # with a proxy resolves over DoH (core-19). Both are user values on purpose: DoHController stands down when
    # `network.trr.uri` has one. `bootstrapAddr` finds the DoH host without a DNS lookup (Cloudflare's anycast, certificate
    # still checked against the name). Only `localhost` is excluded: Firefox's list also holds `local`, which would send a
    # `*.local` name of a proxied session to the host's resolver, and a page would read the host.
    fixed("network.trr.uri", "https://mozilla.cloudflare-dns.com/dns-query", source=_DOH),
    fixed("network.trr.bootstrapAddr", "162.159.61.4", source=_DOH),
    fixed("network.trr.builtin-excluded-domains", "localhost", source=_DOH),
    # The build the engine derives from re-enables cipher 0xC009, which retail does not offer.
    fixed("security.ssl3.ecdhe_ecdsa_aes_128_sha", False, source=_TLS),
    # The DNS times a page reads for a new name are born in the channel's DNS prefetch, which Mozilla turns off behind a
    # proxy: kept on, its lookups go over DoH through the context's proxy. With the second, the connection and the prefetch
    # use the same origin attributes: one cache record, one DoH question per type, connections partitioned by top-level
    # site. `network.dns.disablePrefetch*` stay at the engine default: do not declare them.
    fixed("network.dns.prefetch_via_proxy", True, source=_PREFETCH),
    fixed("privacy.partition.network_state.connection_with_proxy", True, source=_PREFETCH),
    # The browser loads no page outside its context: the thumbnails of Top Sites and Places are such loads, so their
    # capture is off (both entry points of BackgroundPageThumbs read this pref).
    fixed("browser.pagethumbnails.capturing_disabled", True, source=_CONTEXT),
) + tuple(fixed(rollout.pref, rollout.value, source="the Mozilla rollout %s (%s)" % (rollout.slug, rollout.url))
          for rollout in ROLLOUTS)
