"""Performance and boot speed profiling tests for the Mailgun SDK."""

import os
import subprocess
import sys
import time


class TestBootPerformance:
    """Class to profile SDK cold-boot initialization and import overhead."""

    def test_client_boot_profile(self) -> None:
        """Profile the SDK boot time.

        Placing the import INSIDE the profiled function ensures we capture
        the exact cost of Python crawling the disk to compile the modules
        (assuming this test runs in an isolated worker or as a script).
        """
        profiler_script = """
import cProfile
import pstats
import time

profiler = cProfile.Profile()
profiler.enable()
t0 = time.perf_counter()

import mailgun.client

_client = mailgun.client.Client(auth=("api", "key"))
boot_elapsed = time.perf_counter() - t0

profiler.disable()

stats = pstats.Stats(profiler).sort_stats("tottime")

print("\\n--- TOP 20 TIME-CONSUMING OPERATIONS ---")
stats.print_stats(20)
print(f"BOOT_ELAPSED={boot_elapsed:.6f}")
"""

        # Strip coverage subprocess hooks so cold-boot stays < 1.0s under pytest --cov
        clean_env = os.environ.copy()
        for key in (
            "COV_CORE_SOURCE",
            "COV_CORE_CONFIG",
            "COV_CORE_DATAFILE",
            "COVERAGE_PROCESS_START",
        ):
            clean_env.pop(key, None)

        start_time = time.perf_counter()

        # Execute the script in a sterile subprocess to bypass pytest's sys.modules cache
        result = subprocess.run(
            [sys.executable, "-c", profiler_script],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            env=clean_env,
        )

        end_time = time.perf_counter()

        # Output the exact cProfile stats to the Pytest console
        print(result.stdout)

        boot_elapsed: float | None = None
        for line in result.stdout.splitlines():
            if line.startswith("BOOT_ELAPSED="):
                boot_elapsed = float(line.split("=", maxsplit=1)[1])
                break

        total_wall_clock = end_time - start_time
        print(f"\033[1;32mTotal Subprocess Wall-Clock Time: {total_wall_clock:.4f}s\033[0m")

        # Guardrail to ensure cProfile-instrumented import + Client() stays bounded under CI load
        assert boot_elapsed is not None
        assert boot_elapsed < 5.0, f"SDK import + Client() exceeded 5.0s ({boot_elapsed:.4f}s)"
        assert total_wall_clock < 10.0, (
            f"Cold boot subprocess exceeded 10.0s threshold ({total_wall_clock:.4f}s)"
        )


if __name__ == "__main__":
    test_instance = TestBootPerformance()
    test_instance.test_client_boot_profile()
