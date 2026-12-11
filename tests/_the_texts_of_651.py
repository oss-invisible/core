"""The three texts of the case #651, as the core 72.86.0 wrote them, kept byte for byte.

The decision `page-15`, the module `_webrtc_network.py` and the test `test_webrtc_network_declaration.py` of that core each said, in one paragraph, that a
session on a dual-stack network shows only IPv4, as a declared gap, and named no reference to a test against retail or stock. The check of the
differences did not see them. `test_the_three_texts_of_the_case_651_are_each_reported_with_no_reference` runs the check on a repository made of these
three paragraphs.

Each entry is the paragraph the check reads (the lines FIRST to LAST of PATH at COMMIT: `git show COMMIT:PATH`), as UTF-8 text with no final line break,
in base64: this repository holds no sentence of that kind without a reference, and this file is scanned like every other. SHA256 is the sha256 of the
bytes of the text. `text_of` gives the text back, and the test that uses it checks the sha256 first.
"""
from __future__ import annotations

import base64
import hashlib

COMMIT = "e6898b8f34722d19ff1b73eedee8cf5ae468dbdb"
TEXTS = (
    {
        "path": "docs/decisions/page-15-the-network-of-the-machine-is-declared-by-the-core.md",
        "first": 7,
        "last": 15,
        "sha256": "e0aada9ec1c76aac2da1d37b416636bca90cb25bf58f71f6363e3ce7432118b1",
        "base64": (
            "VGhlIGVuZ2luZSBhbnN3ZXJzIGZyb20gdGhpcyBkZWNsYXJhdGlvbiBhdCB0aGUgdGhyZWUgcG9pbnRzIHdoZXJlIHRoZSBob3N0"
            "IHdvdWxkIGJlIHJlYWQgKHRoZSBpbnRlcmZhY2UgbGlzdCwgdGhlIGRlZmF1bHQgcm91dGUsIHRoZSBhZGRyZXNzIGFuZCBwb3J0"
            "IG9mIGEgYm91bmQgc29ja2V0KSBhbmQgbmV2ZXIgcmVhZHMgdGhlIGFkYXB0ZXJzLiBXaXRob3V0IGEgZGVjbGFyYXRpb24gdGhl"
            "cmUgYXJlIG5vIGludGVyZmFjZXMsIHNvIHRoZXJlIGlzIG5vIGhvc3QgY2FuZGlkYXRlIGFuZCBhbiBlcnJvciBpbiB0aGUgbG9n"
            "LiAqUXVlc3Rpb246KiBEb2VzIGV2ZXJ5IHNlc3Npb24gZGVjbGFyZSBgU1RFQUxUSEZPWF9XRUJSVENfTkVUV09SS2AgaW4gdGhl"
            "IGZvcm0gYHY0PS4uLjt2Nj0uLi47cDY9Li4uYCwgd2l0aCB0aGUgZW5naW5lIGFuc3dlcmluZyBmcm9tIGl0IGF0IHRoZSBpbnRl"
            "cmZhY2UgbGlzdCwgZGVmYXVsdCByb3V0ZSBhbmQgYm91bmQgc29ja2V0IGFuZCBuZXZlciByZWFkaW5nIHRoZSBhZGFwdGVycyAo"
            "ZmlsZTpsaW5lLCB0ZXN0KT8KLSBgdjRgIGlzIG9uZSBSRkMgMTkxOCBhZGRyZXNzIGRyYXduIGZyb20gdGhlIHNlZWQgd2l0aCB0"
            "aGUgZnJlcXVlbmNpZXMgb2YgYSBtZWFzdXJlZCBwb3B1bGF0aW9uIG9mIGhvbWUgTEFOcy4gVGhlIGVuZ2luZSByZWZ1c2VzIHB1"
            "YmxpYywgQ0dOQVQsIG11bHRpY2FzdCwgbG9vcGJhY2sgYW5kIGxpbmstbG9jYWwgYWRkcmVzc2VzLCBgMC54YCwgYW5kIGEgbmV0"
            "d29yayBvciBicm9hZGNhc3QgYWRkcmVzcy4gVGhlIGFkZHJlc3MgaXMgbmV2ZXIgdGhlIG5ldHdvcmssIHRoZSBnYXRld2F5IG9y"
            "IHRoZSBicm9hZGNhc3QgYWRkcmVzcyBvZiBpdHMgc3VibmV0LiAqUXVlc3Rpb246KiBJcyBgdjRgIG9uZSBSRkMgMTkxOCBhZGRy"
            "ZXNzIGRyYXduIGZyb20gdGhlIHNlZWQgd2l0aCB0aGUgZnJlcXVlbmNpZXMgb2YgYSBtZWFzdXJlZCBwb3B1bGF0aW9uIG9mIExB"
            "TnMsIGFuZCBkb2VzIHRoZSBlbmdpbmUgcmVmdXNlIHB1YmxpYywgQ0dOQVQsIG11bHRpY2FzdCwgbG9vcGJhY2ssIGxpbmstbG9j"
            "YWwsIGAwLnhgLCBuZXR3b3JrIGFuZCBicm9hZGNhc3QgYWRkcmVzc2VzIChmaWxlOmxpbmUsIHRlc3QpPwotIElQdjYgaXMgb25l"
            "IGZhY3QgZm9yIHRoZSB3aG9sZSBicm93c2VyLiBgdjY9MGAgbWVhbnMgbm8gSVB2NiBmb3IgSUNFLCBETlMgYW5kIEhUVFAgYWxp"
            "a2UuIFRoZSBlbmdpbmUgZGVyaXZlcyBgbmV0d29yay5kbnMuZGlzYWJsZUlQdjZgIGZyb20gdGhpcyBzYW1lIGRlY2xhcmF0aW9u"
            "LCBvbmNlLCBzbyB0aGUgY29yZSB3cml0ZXMgbm8gcHJlZiBmb3IgaXQuIGB2Nj0xYCBuZWVkcyBhIGdsb2JhbCB1bmljYXN0IHBy"
            "ZWZpeCB3cml0dGVuIGFzIGA8cHJlZml4Pjo6LzY0YCwgd2hpY2ggdGhlIGNvcmUgdmFsaWRhdGVzIChubyBmb3VyLWdyb3VwIGZv"
            "cm0sIG5vIGRvY3VtZW50YXRpb24sIFRlcmVkbyBvciA2dG80IHByZWZpeCkuIFRoZSBjb3JlIHdyaXRlcyBgdjY9MWAgb25seSB3"
            "aGVuIHRoZSBleGl0IGhhcyBJUHY2IGFuZCB0aGUgcm9hZCBmb3IgaXQgaXMgcHJvdmVuLiBOb3RoaW5nIHByb3ZlcyB0aGF0IHJv"
            "YWQgdG9kYXksIHNvIHRoZSBjb3JlIHdyaXRlcyBgMGAuICpRdWVzdGlvbjoqIElzIGB2NmAgb25lIGZhY3QgZm9yIHRoZSBicm93"
            "c2VyLCB3aXRoIGBuZXR3b3JrLmRucy5kaXNhYmxlSVB2NmAgZGVyaXZlZCBieSB0aGUgZW5naW5lIGFuZCBgdjY9MWAgbmVlZGlu"
            "ZyBhIHZhbGlkYXRlZCBgPHByZWZpeD46Oi82NGAsIGFuZCBkb2VzIHRoZSBjb3JlIHdyaXRlIGAwYCB0b2RheSAoZmlsZTpsaW5l"
            "LCB0ZXN0KT8KLSBUaGUgZGVmYXVsdCByb3V0ZSBvZiBhIGZhbWlseSBpcyB0aGUgZGVjbGFyZWQgYWRkcmVzcyBvZiB0aGF0IGZh"
            "bWlseS4gVGhlcmUgaXMgbm8gcHJvYmUuICpRdWVzdGlvbjoqIElzIHRoZSBkZWZhdWx0IHJvdXRlIG9mIGEgZmFtaWx5IHRoZSBk"
            "ZWNsYXJlZCBhZGRyZXNzIG9mIHRoYXQgZmFtaWx5LCB3aXRoIG5vIHByb2JlIChzZXJpZXMgdGVzdCk/Ci0gVGhlIGhvc3QgcG9y"
            "dHMgYXJlIGNob3NlbiBieSB0aGUgZW5naW5lIGNvZGUgZm9yIGVhY2ggY29ubmVjdGlvbjogY29uc2VjdXRpdmUgaW4gdGhlIG9y"
            "ZGVyIHRoZSBzb2NrZXRzIGFyZSBtYWRlLCBmcm9tIGEgcmFuZG9tIGJhc2UgaW4gNDkxNTItNjU1MzUsIG5ldyBmb3IgZXZlcnkg"
            "Y29ubmVjdGlvbiwgYXMgV2luZG93cyBkb2VzLiBUaGV5IGFyZSBub3QgZGVjaWRlZCBieSB0aGUga2VybmVsIGFuZCBub3QgZGVy"
            "aXZlZCBmcm9tIHRoZSBzZWVkLCBiZWNhdXNlIHR3byB2aXNpdHMgb2YgdGhlIHNhbWUgc2VlZCBtdXN0IG5vdCBzaGFyZSB0aGVt"
            "LiBBIGJ1c3kgcG9ydCBpcyBza2lwcGVkLiAqUXVlc3Rpb246KiBEb2VzIHRoZSBlbmdpbmUgcGljayBob3N0IHBvcnRzIGNvbnNl"
            "Y3V0aXZlbHkgZnJvbSBhIHJhbmRvbSBiYXNlIGluIDQ5MTUyLTY1NTM1LCBuZXcgcGVyIGNvbm5lY3Rpb24sIHNraXBwaW5nIGEg"
            "YnVzeSBwb3J0LCBhbmQgbm90IGZyb20gdGhlIGtlcm5lbCBvciB0aGUgc2VlZCAoc2VyaWVzIHRlc3QpPwotIFRoZSBrZXJuZWwg"
            "c29ja2V0IGlzIGJvdW5kIHRvIHRoZSB3aWxkY2FyZCBvZiBpdHMgZmFtaWx5IG9uIHRoZSBwb3J0IG9mIHRoZSBjb25uZWN0aW9u"
            "IGFuZCByZXBvcnRzIHRoZSBkZWNsYXJlZCBhZGRyZXNzIHdpdGggdGhhdCBwb3J0LiBUd28gY29ubmVjdGlvbnMgb2YgdGhlIHNh"
            "bWUgcGFnZSBwYWlyIGhvc3QgdG8gaG9zdCBvbiB0aGUgYW5ub3VuY2VkIGNhbmRpZGF0ZXMuIEEgc2VydmVyIG9uIGxvY2FsaG9z"
            "dCBpcyBub3QgdG91Y2hlZC4gKlF1ZXN0aW9uOiogSXMgdGhlIGtlcm5lbCBzb2NrZXQgYm91bmQgdG8gdGhlIHdpbGRjYXJkIG9m"
            "IGl0cyBmYW1pbHkgb24gdGhlIGNvbm5lY3Rpb24ncyBwb3J0IGFuZCByZXBvcnRpbmcgdGhlIGRlY2xhcmVkIGFkZHJlc3MsIHdp"
            "dGggdHdvIGNvbm5lY3Rpb25zIHBhaXJpbmcgaG9zdCB0byBob3N0IGFuZCBhIGxvY2FsaG9zdCBzZXJ2ZXIgdW50b3VjaGVkICh0"
            "ZXN0KT8KLSBUaGUgbUROUyByZXNwb25kZXIgb2YgdGhlIHBhcmVudCBqb2lucyB0aGUgZ3JvdXAgb24gYDEyNy4wLjAuMWAgYW5k"
            "IHRhbGtzIGZyb20gdGhlcmUsIHNvIHRoZSBgLmxvY2FsYCBuYW1lcyBtYWtlIHRoZSByZWFsIHJvdW5kIHRyaXAgb2YgdGhlIHJl"
            "dGFpbCBhbmQgYW5zd2VyIHdpdGggdGhlIGRlY2xhcmVkIGFkZHJlc3MuICpRdWVzdGlvbjoqIERvZXMgdGhlIG1ETlMgcmVzcG9u"
            "ZGVyIG9mIHRoZSBwYXJlbnQgam9pbiBvbiBgMTI3LjAuMC4xYCBhbmQgYW5zd2VyIGAubG9jYWxgIG5hbWVzIHdpdGggdGhlIGRl"
            "Y2xhcmVkIGFkZHJlc3MgYWZ0ZXIgYSByZWFsIHJvdW5kIHRyaXAgKHRlc3QpPwotIEEgZGlyZWN0IHNlc3Npb24gb24gYSBob3N0"
            "IHdpdGggSVB2NiBhbmQgbm8gSVB2NCByb3V0ZSBpcyByZWZ1c2VkIHdpdGggYEdlb1RpbWV6b25lRXJyb3JgIChga2luZD0iaXB2"
            "Nl9vbmx5X25vX3Byb3h5ImApLCBiZWNhdXNlIGl0IHdvdWxkIGhhdmUgbm8gY29ubmVjdGl2aXR5LiAqUXVlc3Rpb246KiBJcyBh"
            "IGRpcmVjdCBzZXNzaW9uIG9uIGEgaG9zdCB3aXRoIElQdjYgYW5kIG5vIElQdjQgcm91dGUgcmVmdXNlZCB3aXRoIGBHZW9UaW1l"
            "em9uZUVycm9yYCAoYGtpbmQ9ImlwdjZfb25seV9ub19wcm94eSJgKSAodGVzdCk/Ci0gRGVjbGFyZWQgcmVzaWR1YWwgZGlmZmVy"
            "ZW5jZTogd2l0aCBgdjY9MGAsIGEgc2Vzc2lvbiBvbiBhIGR1YWwtc3RhY2sgbmV0d29yayBzaG93cyBvbmx5IElQdjQsIHRoZSBz"
            "aGFwZSBvZiBhIGhvbWUgd2l0aG91dCBJUHY2LiAqUXVlc3Rpb246KiBPbiBhIGR1YWwtc3RhY2sgbmV0d29yayB3aXRoIGB2Nj0w"
            "YCwgZG9lcyB0aGUgc2Vzc2lvbiBzaG93IG9ubHkgSVB2NCBhcyBkZWNsYXJlZCAodGVzdCk/"
        ),
    },
    {
        "path": "src/invisible_core/_webrtc_network.py",
        "first": 34,
        "last": 39,
        "sha256": "c4784d37b44c24194a9af0cdde4cdc96946b3358b338acbfd4bb918293786f48",
        "base64": (
            "REVDTEFSRUQgUkVTSURVQUwgRElGRkVSRU5DRS4gYGB2NmBgIGlzIGBgMGBgIGZvciBldmVyeSBzZXNzaW9uIHRvZGF5LCBzbyBh"
            "IGRpcmVjdCBzZXNzaW9uIG9uIGEgZHVhbC1zdGFjayBuZXR3b3JrCmRlY2xhcmVzIG9ubHkgSVB2NDogdGhlIHNoYXBlIG9mIGEg"
            "aG9tZSB3aXRob3V0IElQdjYsIHdoaWNoIGlzIGFib3V0IGhhbGYgb2YgdGhlIHVzZXJzIChHb29nbGUgbWVhc3VyZWQgNTAuMSUg"
            "b3ZlciBJUHY2IG9uCjIwMjYtMDMtMjgsIGh0dHBzOi8vcHVsc2UuaW50ZXJuZXRzb2NpZXR5Lm9yZy9ibG9nLzE4LXllYXJzLWxh"
            "dGVyLWlwdjYtcmVhY2hlcy1tYWpvcml0eSkuIEEgcmV0YWlsIEZpcmVmb3ggb24gdGhlIHNhbWUKZHVhbC1zdGFjayBtYWNoaW5l"
            "IHdvdWxkIGFsc28gc2hvdyBhbiBJUHY2IGhvc3QgYW5kIGFuIElQdjYgc3JmbHguIGBgdjZgYCBiZWNvbWVzIDEgb25seSB3aGVu"
            "IHRoZSBFWElUIChwcm94eSBvciBkaXJlY3QpIGhhcwpJUHY2IGFuZCB0aGUgcm9hZCBmb3IgaXQgaXMgcHJvdmVuOyBubyBtZWFz"
            "dXJlbWVudCBvZiB0aGUgZXhpdCdzIElQdjYgaXMgd3JpdHRlbiB1bnRpbCB0aGF0IHByb29mIGV4aXN0cywgYmVjYXVzZSBpdHMg"
            "cmVzdWx0CndvdWxkIGJlIEFORGVkIHdpdGggYSBwcm9vZiB0aGF0IGlzIGFsd2F5cyBmYWxzZS4="
        ),
    },
    {
        "path": "tests/test_webrtc_network_declaration.py",
        "first": 12,
        "last": 13,
        "sha256": "57d0157b3b76968d592f7dd39520b089bc59cd4b1356011a1d34a547d527f166",
        "base64": (
            "VGhlIHNhbWUgc2VlZCBnaXZlcyB0aGUgc2FtZSBkZWNsYXJhdGlvbiBvbiBldmVyeSBtYWNoaW5lIGFuZCB3aXRoIG9yIHdpdGhv"
            "dXQgYSBwcm94eTogdGhlIGVuZ2luZSBubyBsb25nZXIgcmVhZHMgdGhlIGhvc3QncwphZGFwdGVycywgc28gYSBzZXNzaW9uIHdp"
            "dGhvdXQgYSBwcm94eSBkZWNsYXJlcyB0aGUgc2FtZSBtYWNoaW5lIChJUHY2IHN0YXlzIDAsIGEgZGVjbGFyZWQgcmVzaWR1YWwg"
            "ZGlmZmVyZW5jZSku"
        ),
    },
)


def text_of(item: dict) -> str:
    """The paragraph of one entry, as it was in the file at COMMIT."""
    return base64.b64decode(item["base64"]).decode("utf-8")


def sha256_of(item: dict) -> str:
    return hashlib.sha256(base64.b64decode(item["base64"])).hexdigest()
