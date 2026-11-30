# core-12: WebRTC, the core declares only the network of the machine

**Rule.** For WebRTC the core states one fact that does not come from the network: the network of the machine.
- `media.peerconnection.ice.obfuscate_host_addresses` is true, so host candidates are `.local` names, as in the retail browser.
- The core declares the network of the machine in `STEALTHFOX_WEBRTC_NETWORK`, for every session, with or without a proxy. One private IPv4 address is drawn from the seed. IPv6 is declared only when the exit has it and the road for it is proven; the core declares `v6=0` for every session.
- On candidates the core decides nothing else. It declares no srflx, no public IP and no IPv6 filter. The srflx belongs to the exit and the engine produces it from the relay (`firefox_antidetect_patch: fingerprint/webrtc/declared-network/FEATURE.md` and `firefox_antidetect_patch: network/proxy-udp/FEATURE.md`). The one UDP fact the core provides is the measured exit of a SOCKS5 proxy, sent with the proxy command ([core-11](core-11-one-proxy-endpoint-and-no-road-around-it.md)).
- `build_launch_env` of the core and the wrapper's `build_env` write the same declaration.
- The names `STEALTHFOX_WEBRTC_PUBLIC_IP` and `STEALTHFOX_WEBRTC_DISABLE_IPV6` do not exist. The core writes no pref that repeats the address or the IPv6 fact.

**Enforced by.** `tests/test_webrtc_network_declaration.py::test_the_same_seed_gives_the_same_declaration_everywhere` and `::test_every_session_declares_the_network_with_or_without_a_proxy` fail when the declaration depends on the host or is missing in a session. `tests/test_webrtc_network_declaration.py::test_the_declaration_travels_in_the_environment_variable_the_registry_names`, `::test_the_address_is_declared_once_and_no_pref_repeats_it` and `::test_ipv6_is_one_fact_and_the_core_writes_no_pref_for_it` fail when the declaration moves to a pref or is repeated. `tests/test_the_old_udp_road_is_gone.py::test_a_proxied_session_writes_no_udp_switch`, `::test_the_launch_environment_carries_only_the_network_declaration`, `::test_session_geo_declares_no_srflx` and `::test_the_registry_has_no_name_for_the_old_road` fail when an srflx, a public IP, an IPv6 switch or a UDP pref is declared. `tests/test_the_old_udp_road_is_gone.py::test_there_is_no_udp_probe_module` fails when a module that probes UDP capability exists.

**Why.** A host candidate would show the LAN address, and public candidates must equal the address the site sees, which they can only do if they are born from the exit. The srflx belongs to the exit and the engine makes it from the relay: a value of the core beside the true one can only diverge. The declared network is the one WebRTC value a page reads that is not born from the network.

**Files.** `src/invisible_core/_webrtc_network.py`, `src/invisible_core/environment.py`, `src/invisible_core/launch.py`, `src/invisible_core/prefs.py`, `invisible_playwright: src/invisible_playwright/launcher.py`, `firefox_antidetect_patch: fingerprint/webrtc/declared-network/FEATURE.md`.

**Don't.**
- Add `STEALTHFOX_WEBRTC_PUBLIC_IP`, `STEALTHFOX_WEBRTC_DISABLE_IPV6`, a host-address pref, or a probe of the UDP capability of the exit.
- Turn off the mDNS obfuscation, or write the network as a pref.
