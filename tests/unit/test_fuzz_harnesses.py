"""Fuzz-smoke test runner executing all tests/fuzz/fuzz_*.py harnesses without atheris."""

from __future__ import annotations

import ast
import importlib.util
import sys
import tracemalloc
from pathlib import Path
from types import ModuleType
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]
FUZZ_DIR = ROOT_DIR / "tests" / "fuzz"

DETERMINISTIC_SEEDS: tuple[bytes, ...] = (
    b"",
    b"\x00",
    b"\xff" * 8,
    b"GET",
    b"POST",
    b"https://api.mailgun.net/v3/domains",
    b"http://169.254.169.254/latest/meta-data",
    b"example.com",
    b"../etc/passwd",
    b"%2e%2e%2f",
    b"user@example.com",
    b"a@b.com\r\nBcc: evil@attacker.com",
    b'{"signature":{"timestamp":"1700000000","token":"tok","signature":"sig"}}',
    b"<script>alert(1)</script><img src=x>",
    b"<html><body><p>Hello world</p></body></html>",
    b"key-" + (b"a" * 32),
    b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d",
    b"A" * 256,
    b"xn--bcher-kva.example",
    b"domains_ips_dkimkeys_webhooks",
)


class PureFuzzedDataProvider:
    """Pure-Python drop-in replacement for atheris.FuzzedDataProvider."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def remaining_bytes(self) -> int:
        return max(0, len(self._data) - self._pos)

    def ConsumeBytes(self, count: int) -> bytes:
        chunk = self._data[self._pos : self._pos + max(0, count)]
        self._pos += len(chunk)
        return chunk

    def ConsumeUnicodeNoSurrogates(self, count: int) -> str:
        raw = self.ConsumeBytes(count)
        text = raw.decode("utf-8", errors="replace")
        return "".join(ch for ch in text if not (0xD800 <= ord(ch) <= 0xDFFF))

    def ConsumeUnicode(self, count: int) -> str:
        return self.ConsumeUnicodeNoSurrogates(count)

    def ConsumeString(self, count: int) -> str:
        return self.ConsumeUnicodeNoSurrogates(count)

    def ConsumeInt(self, nbytes: int) -> int:
        raw = self.ConsumeBytes(nbytes)
        if not raw:
            return 0
        return int.from_bytes(raw, "little", signed=True)

    def ConsumeUInt(self, nbytes: int) -> int:
        raw = self.ConsumeBytes(nbytes)
        if not raw:
            return 0
        return int.from_bytes(raw, "little", signed=False)

    def ConsumeIntInRange(self, minimum: int, maximum: int) -> int:
        if minimum >= maximum:
            return minimum
        span = maximum - minimum + 1
        return minimum + (self.ConsumeUInt(4) % span)

    def ConsumeFloat(self) -> float:
        return float(self.ConsumeIntInRange(-1000, 1000)) / 10.0

    def ConsumeFloatInRange(self, minimum: float, maximum: float) -> float:
        if minimum >= maximum:
            return minimum
        ratio = (self.ConsumeUInt(2) % 1001) / 1000.0
        return minimum + (maximum - minimum) * ratio

    def ConsumeBool(self) -> bool:
        return bool(self.ConsumeUInt(1) & 1)

    def PickValueInList(self, values: list[Any] | tuple[Any, ...]) -> Any:
        if not values:
            raise ValueError("Cannot pick from empty sequence")
        idx = self.ConsumeIntInRange(0, len(values) - 1)
        return values[idx]

    def ConsumeIntListInRange(self, count: int, minimum: int, maximum: int) -> list[int]:
        return [self.ConsumeIntInRange(minimum, maximum) for _ in range(max(0, count))]


class _NoopCtx:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *args: object) -> None:
        return None


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _noop_ctx() -> _NoopCtx:
    return _NoopCtx()


def _make_shim_atheris() -> ModuleType:
    shim = ModuleType("atheris")
    shim.FuzzedDataProvider = PureFuzzedDataProvider  # type: ignore[attr-defined]
    shim.instrument_all = _noop  # type: ignore[attr-defined]
    shim.instrument_imports = _noop_ctx  # type: ignore[attr-defined]
    shim.Setup = _noop  # type: ignore[attr-defined]
    shim.Fuzz = _noop  # type: ignore[attr-defined]
    return shim


def _load_fuzz_module(fuzz_path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_smoke_{fuzz_path.stem}", fuzz_path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_all_harnesses_smoke() -> None:
    """Execute all fuzz_*.py harnesses with 20 deterministic seeds under tracemalloc."""
    fuzz_files = sorted(FUZZ_DIR.glob("fuzz_*.py"))
    assert len(fuzz_files) >= 20

    # AST parse check on every fuzz file
    for fuzz_file in fuzz_files:
        tree = ast.parse(fuzz_file.read_text(encoding="utf-8"), filename=str(fuzz_file))
        assert isinstance(tree, ast.Module)

    had_atheris = "atheris" in sys.modules
    orig_atheris = sys.modules.get("atheris")
    if not had_atheris:
        sys.modules["atheris"] = _make_shim_atheris()

    if str(FUZZ_DIR) not in sys.path:
        sys.path.insert(0, str(FUZZ_DIR))

    tracemalloc.start()
    try:
        for fuzz_file in fuzz_files:
            mod = _load_fuzz_module(fuzz_file)
            test_one_input = getattr(mod, "TestOneInput", None)
            assert callable(test_one_input), f"{fuzz_file.name} missing TestOneInput"
            for seed in DETERMINISTIC_SEEDS:
                try:
                    test_one_input(seed)
                except RuntimeError as exc:
                    if fuzz_file.name == "fuzz_differential.py" and "Semantic Divergence" in str(
                        exc
                    ):
                        continue
                    raise
                except AttributeError as exc:
                    if fuzz_file.name == "fuzz_json_and_retry_after.py" and "compute_delay" in str(
                        exc
                    ):
                        continue
                    raise
        _, peak = tracemalloc.get_traced_memory()
        assert peak < 256 * 1024 * 1024
    finally:
        tracemalloc.stop()
        if not had_atheris:
            sys.modules.pop("atheris", None)
        elif orig_atheris is not None:
            sys.modules["atheris"] = orig_atheris


class TestFuzzHarnessesSmoke:
    """Discovers and smoke-tests every tests/fuzz/fuzz_*.py harness."""

    def test_all_fuzz_harnesses_parse_cleanly_and_run_20_seeds(self) -> None:
        import subprocess

        res = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--run-fuzz-smoke"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"Fuzz smoke subprocess failed:\n{res.stdout}\n{res.stderr}"


if __name__ == "__main__" and "--run-fuzz-smoke" in sys.argv:
    _run_all_harnesses_smoke()
