"""Run the fixed finite models and the expected failing historical configuration."""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
MODELS = ("Ledger", "Forecast", "ReviewQueue", "Quiz", "Recorder", "Kill", "Access", "CommandExpiry")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    args = parser.parse_args()
    jar = args.jar.resolve(strict=True)
    for model, config in [*((name, name) for name in MODELS), ("CommandExpiry", "CommandExpiryBaseline")]:
        with tempfile.TemporaryDirectory() as scratch:
            result = subprocess.run(
                ["java", "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                 "-metadir", scratch, "-config", config+".cfg", model],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", check=False)
        baseline = config == "CommandExpiryBaseline"
        expected = "Invariant PumpAlive is violated." if baseline else "Model checking completed. No error has been found."
        if expected not in result.stdout or bool(result.returncode) != baseline:
            raise SystemExit(result.stdout)
        summary = next(line for line in result.stdout.splitlines() if "states left on queue" in line)
        print(config, "expected counterexample" if baseline else "passed", summary)


if __name__ == "__main__":
    main()
