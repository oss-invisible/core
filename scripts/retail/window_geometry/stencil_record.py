"""What the `stencil` step keeps of a page's WebGL stencil masks, and when the record is whole (pure: no browser, no Windows).

The page (stencil.html) makes a WebGL context for each of CONTEXTS (`<version>_stencil_<bool>`: the context attribute stencil false and
true, for 'webgl' and 'webgl2'), reads its stencil attribute, its renderer and vendor, and runs STEPS on it twice: in order on one context
(`cumulative`) and each on a fresh one (`isolated`). Each step records the getError() right after the call (`error`), the five parameters
of PARAMETERS as numbers, and the getError() after the reads (`error_after_read`). A context the browser could not make is the value
`no <version>`: a value, not a failure. Printed and compared a with b, never judged on the values.
"""
from __future__ import annotations

from typing import Any, Dict, List

#: The four contexts, by the name the page gives them.
CONTEXTS = ("webgl_stencil_false", "webgl_stencil_true", "webgl2_stencil_false", "webgl2_stencil_true")
#: The steps, in the order they run, by the name the page gives them.
STEPS = ("creation", "stencilMask_0x1ff", "stencilFunc_ALWAYS_0_0x1ff", "stencilMaskSeparate_BACK_0x2ff",
         "stencilFuncSeparate_BACK_ALWAYS_0_0x3ff", "stencilMask_minus1", "stencilMask_0x1ffffffff")
#: The two ways each step runs.
MODES = ("cumulative", "isolated")
#: What each step reads, in the order the page reads it.
PARAMETERS = ("STENCIL_VALUE_MASK", "STENCIL_WRITEMASK", "STENCIL_BACK_VALUE_MASK", "STENCIL_BACK_WRITEMASK", "STENCIL_BITS")
#: What a context's record carries besides its two modes.
IDENTITY = ("context_stencil", "renderer", "vendor", "unmasked_renderer", "unmasked_vendor")


def is_no_context(value: Any, version: str) -> bool:
    """The value a context that could not be made is recorded as."""
    return value == "no " + version


def _step_whole(read: Any, version: str) -> bool:
    if is_no_context(read, version):
        return True
    return (isinstance(read, dict) and "error" in read and "error_after_read" in read and all(p in read for p in PARAMETERS))


def context_is_whole(name: str, record: Any) -> bool:
    """A context is whole when it is `no webgl` / `no webgl2` (for its own version), or has its identity and, in each mode, every step."""
    version = name.split("_")[0]
    if is_no_context(record, version):
        return True
    if not isinstance(record, dict) or not all(k in record for k in IDENTITY):
        return False
    for mode in MODES:
        steps = record.get(mode)
        if not isinstance(steps, dict) or sorted(steps) != sorted(STEPS) or not all(_step_whole(s, version) for s in steps.values()):
            return False
    return True


def is_complete(contexts: Any) -> bool:
    """The record of the step: every one of CONTEXTS, each whole."""
    return (isinstance(contexts, dict) and sorted(contexts) == sorted(CONTEXTS)
            and all(context_is_whole(name, contexts[name]) for name in CONTEXTS))


def step_line(read: Any) -> str:
    """One step's reading on a line: the error after the call, the parameters, the error after the reads."""
    if not isinstance(read, dict):
        return str(read)
    threw = f" threw {read['threw']!r}" if "threw" in read else ""
    return (f"error {read.get('error')}{threw} " + " ".join(f"{p.replace('STENCIL_', '')} {read.get(p)}" for p in PARAMETERS)
            + f" error after reads {read.get('error_after_read')}")


def lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """The step as lines for the judge: the scale, then for each context its identity and, per mode and step, what was read."""
    out = [f"    {step_name}: scale {step.get('scale')}"]
    for name in CONTEXTS:
        record = (step.get("contexts") or {}).get(name)
        if not isinstance(record, dict):
            out.append(f"    {step_name} {name}: {record}")
            continue
        out.append(f"    {step_name} {name}: context stencil attribute {record.get('context_stencil')} ; renderer {record.get('renderer')!r} "
                   f"vendor {record.get('vendor')!r} ; unmasked renderer {record.get('unmasked_renderer')!r} unmasked vendor "
                   f"{record.get('unmasked_vendor')!r}")
        for mode in MODES:
            for step_read in STEPS:
                out.append(f"    {step_name} {name} {mode} {step_read}: {step_line((record.get(mode) or {}).get(step_read))}")
    return out
