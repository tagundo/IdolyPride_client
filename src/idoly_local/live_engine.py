"""Host-native adapter for the C ABI, version 1, of the live engine that began as Solis live-v5.

The native engine receives prepared JSON and returns plain api.LiveResult
protobuf bytes. Schema validation and account settlement belong to the caller.
Go shared libraries remain loaded for the lifetime of this Python process.
"""
from __future__ import annotations

import ctypes
import json
from pathlib import Path
import threading

from .rpc import RpcCode, RpcFailure


# The rules of the library that this version ships, stored with every new live.
# live_input.py is frozen, so the name that it holds no longer counts. A reply
# stored under an older name stays valid and is never calculated again.
RULESET = "live-v6"
_ABI_VERSION = 1
_MAX_BYTES = 16 * 1024 * 1024
_LOAD_LOCK = threading.Lock()
_LIBRARIES: dict[Path, ctypes.CDLL] = {}
# Retain rejected handles too: unloading a shared Go runtime is unsupported.
_LOADED_LIBRARIES: list[ctypes.CDLL] = []
_STATUS_CODES = {
    1: RpcCode.INVALID_ARGUMENT,
    2: RpcCode.UNIMPLEMENTED,
    3: RpcCode.DEADLINE_EXCEEDED,
    4: RpcCode.INTERNAL,
}


def _load(path: Path) -> ctypes.CDLL:
    try:
        canonical = Path(path).resolve(strict=True)
        if not canonical.is_file():
            raise OSError("Library is not a regular file")
    except (OSError, RuntimeError, TypeError, ValueError):
        raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Native live engine library is unavailable") from None
    with _LOAD_LOCK:
        if canonical in _LIBRARIES:
            return _LIBRARIES[canonical]
        try:
            library = ctypes.CDLL(str(canonical))
            _LOADED_LIBRARIES.append(library)
            library.IdolyLiveABIVersion.argtypes = []
            library.IdolyLiveABIVersion.restype = ctypes.c_uint32
            library.IdolyLiveFree.argtypes = [ctypes.c_void_p]
            library.IdolyLiveFree.restype = None
            library.IdolyLiveSimulate.argtypes = [
                ctypes.c_void_p, ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t),
            ]
            library.IdolyLiveSimulate.restype = ctypes.c_int
            if library.IdolyLiveABIVersion() != _ABI_VERSION:
                raise ValueError("Unsupported native live ABI")
        except Exception as error:
            # The loader's own reason stays local; only the fixed text is sent.
            raise RpcFailure(RpcCode.FAILED_PRECONDITION,
                             "Native live engine cannot load C ABI version 1") from error
        _LIBRARIES[canonical] = library
        return library


def _serialize(prepared: dict) -> bytes:
    if not isinstance(prepared, dict):
        raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Prepared live input must be a JSON object")
    try:
        encoder = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        chunks = []
        length = 0
        for part in encoder.iterencode(prepared):
            chunk = part.encode("utf-8")
            length += len(chunk)
            if length > _MAX_BYTES:
                raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Prepared live input exceeds 16 MiB")
            chunks.append(chunk)
        return b"".join(chunks)
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Prepared live input is not valid JSON") from None


def _invalid_response() -> RpcFailure:
    return RpcFailure(RpcCode.INTERNAL, "Native live engine returned an invalid C ABI response")


class NativeLiveEngine:
    """Load one host-native library and synchronously calculate prepared lives.

    Instances may be shared across threads. Every call owns distinct input and
    output slots; returned native allocations are copied and freed before return.
    """

    def __init__(self, library: Path):
        self._library = _load(library)

    def simulate(self, prepared: dict) -> bytes:
        raw = _serialize(prepared)
        data = ctypes.create_string_buffer(raw)
        output, failure = ctypes.c_void_p(), ctypes.c_void_p()
        output_length, failure_length = ctypes.c_size_t(), ctypes.c_size_t()
        try:
            status = self._library.IdolyLiveSimulate(
                data, len(raw), ctypes.byref(output), ctypes.byref(output_length),
                ctypes.byref(failure), ctypes.byref(failure_length),
            )
            # Check every length and both shapes before dereferencing anything.
            if output_length.value > _MAX_BYTES or failure_length.value > _MAX_BYTES:
                raise _invalid_response()
            if status == 0:
                if (output.value is None or output_length.value == 0
                        or failure.value is not None or failure_length.value != 0):
                    raise _invalid_response()
                return ctypes.string_at(output, output_length.value)
            if (status not in _STATUS_CODES or output.value is not None or output_length.value != 0
                    or failure.value is None or failure_length.value == 0):
                raise _invalid_response()
            detail = ctypes.string_at(failure, failure_length.value).decode("utf-8", errors="strict")
            raise RpcFailure(_STATUS_CODES[status], "Native live engine: " + detail)
        except RpcFailure:
            raise
        except Exception:
            raise _invalid_response() from None
        finally:
            freed = set()
            failed = False
            for pointer in (output, failure):
                if pointer.value is not None and pointer.value not in freed:
                    freed.add(pointer.value)
                    try:
                        self._library.IdolyLiveFree(pointer)
                    except Exception:
                        # Still attempt the other allocation if one release fails.
                        failed = True
            if failed:
                raise RpcFailure(RpcCode.INTERNAL, "Native live engine could not release its response") from None


class DeferredLiveEngine:
    """Load the library for the first live instead of at server start.

    A host that shares its process with the game uses this: Go's runtime and
    fault handlers appear only when a live needs them, and a missing or rejected
    library refuses that request without ever stopping the server.
    """

    def __init__(self, library: Path):
        self._path = Path(library)
        self._engine = self._reason = self._verified = None

    def status(self) -> dict:
        state = "loaded" if self._engine is not None else "failed" if self._reason is not None else "not_loaded"
        return {"included": self._path.is_file(), "state": state, "verified": self._verified,
                "reason": self._reason}

    def _load(self) -> NativeLiveEngine:
        if self._engine is None:
            try:
                self._engine = NativeLiveEngine(self._path)
            except RpcFailure as failure:
                # Name the signing or platform problem without the container
                # path. The next live retries the load.
                detail = str(failure.__cause__ or failure.details)
                for path in (self._path.resolve(), self._path):
                    detail = detail.replace(str(path), path.name)
                self._reason = detail[:240]
                raise
            self._reason = self._verified = None
        return self._engine

    def simulate(self, prepared: dict) -> bytes:
        result = self._load().simulate(prepared)
        if self._verified is False:  # This live outdates an earlier failed check.
            self._reason = self._verified = None
        return result

    def check(self) -> dict:
        """Complete one real call without live data: an empty input must be refused."""
        try:
            self._load().simulate({})
            failure = _invalid_response()
        except RpcFailure as error:
            failure = error
        self._verified = failure.code == RpcCode.INVALID_ARGUMENT
        if self._verified:
            self._reason = None
        elif self._engine is not None:  # A failed load recorded the loader's reason.
            self._reason = failure.details[:240]
        return self.status()
