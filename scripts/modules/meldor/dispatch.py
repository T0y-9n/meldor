# SPDX-License-Identifier: GPL-3.0-or-later
"""The native Blender backend. A design cannot choose an executable to run."""

from types import SimpleNamespace

try:
    from _bpy import polaris_evaluate as _evaluate
except ImportError:
    _evaluate = None

available = _evaluate is not None
KERNEL = object()


def _call(payload):
    if not available:
        raise RuntimeError("This Blender build does not include the Polaris kernel")
    if not isinstance(payload, str) or not payload.strip() or "\0" in payload:
        raise ValueError("Expected a non-empty Polaris instruction stream")
    result = _evaluate(payload)
    if not result.endswith("end\n"):
        raise ValueError("The geometry result is incomplete")
    return result


def query(line):
    return _call(line).removesuffix("end\n").strip()


def binary_query(command, data):
    from _bpy import polaris_evaluate_binary
    result = polaris_evaluate_binary(command, data)
    if not result.endswith("end\n"):
        raise RuntimeError("The binary inspection report is incomplete")
    return result[:-4].strip()


def run(kernel, *, input, **_):
    if kernel is not KERNEL:
        raise ValueError("Only the built-in geometry kernel is supported")
    return SimpleNamespace(returncode=0, stderr="", stdout=_call(input))


def uv_vectors(command, payload, corners):
    """Decode one little-endian float pair per requested corner."""
    from array import array
    import sys

    response = binary_query(command, bytes(payload))
    if command == "uv_curved_indexed 2" and response == "zero_extent":
        raise ZeroDivisionError("float division by zero")
    if len(response) != corners * 16:
        raise RuntimeError("Unexpected number of UV coordinates")
    values = array('f')
    values.frombytes(bytes.fromhex(response))
    if sys.byteorder != 'little':
        values.byteswap()
    if len(values) != corners * 2:
        raise RuntimeError("Incomplete UV coordinates")
    return values

# Maximum input or output corner count in one UV request to the engine.
UV_BATCH_CORNERS = 4_194_304
