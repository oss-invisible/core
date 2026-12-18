"""The protocol generator reads a type that is an ALIAS of a combinator.

KNOWN-BAD. `parse_type` read the value of `<table>.X = ` with `block()`, which
jumps to the first `{`. `browserTypes.RoadForm = t.Enum([...]);` has no `{` of
its own, so the generator took the body of the NEXT type and failed with
`unparseable type expression: 'browserTypes.RoadForm'`, and the mirror of the
engine that declares the road of a session could not be generated. The value
is now the whole expression, up to the `;` at depth 0.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._gen_protocol import parse_type

pytestmark = pytest.mark.unit

SYNTHETIC = """
const t = require('./PrimitiveTypes');
const browserTypes = {};

// an alias of a combinator: a type with no `{` of its own; the `;` ends it
browserTypes.F = t.Enum(['a', 'b', 'c;d']);
browserTypes.R = {
  a: { x: browserTypes.F },
  b: { y: t.Boolean },
};

const Browser = {
  methods: {
    'use': {
      params: {
        road: browserTypes.R,
        plain: browserTypes.F,
      },
    },
  },
};
"""


def test_an_alias_of_a_combinator_is_that_type_and_a_reference_carries_it():
    params = parse_type(SYNTHETIC)["Browser"]["commands"]["use"]["params"]
    enum = {"k": "Enum", "values": ["a", "b", "c;d"], "ref": "browserTypes.F"}
    assert params["fields"]["plain"] == enum
    assert params["fields"]["road"] == {
        "k": "Object",
        "ref": "browserTypes.R",
        "fields": {
            "a": {"k": "Object", "fields": {"x": enum}},
            "b": {"k": "Object", "fields": {"y": {"k": "Boolean"}}},
        },
    }
