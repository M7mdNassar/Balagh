"""Control the operator's manually loaded macOS worker agent."""

import argparse
import os
import re
import subprocess
from pathlib import Path


def launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, check=False)


def inspect(target: str) -> tuple[bool, str | None]:
    result = launchctl("print", target)
    if result.returncode:
        return False, None
    match = re.search(r"^\s*pid = (\d+)\s*$", result.stdout, flags=re.MULTILINE)
    return True, match[1] if match else None


def terminal_worker_running() -> bool:
    result = subprocess.run(
        [
            "/usr/bin/pgrep",
            "-u",
            str(os.getuid()),
            "-f",
            r"(^|[[:space:]])-m[[:space:]]+balagh\.worker([[:space:]]|$)",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode not in {0, 1}:
        raise RuntimeError("Could not check for another local worker process.")
    return result.returncode == 0


def control(action: str, domain: str, label: str, plist: Path) -> str:
    if launchctl("print", domain).returncode:
        raise RuntimeError(
            "The macOS login session is unavailable. Run this from your Mac terminal."
        )
    target = f"{domain}/{label}"
    loaded, pid = inspect(target)
    if action == "status":
        if pid:
            return f"Balagh worker is running (PID {pid})."
        if terminal_worker_running():
            return "Balagh worker is running outside launchd."
        return "Balagh worker is stopped."
    if action == "stop":
        if loaded and launchctl("bootout", target).returncode and inspect(target)[0]:
            raise RuntimeError("Could not unload the worker. Check launchd and the worker log.")
        if terminal_worker_running():
            return "A Terminal worker is still running. Stop it with Ctrl-C in its terminal."
        return "Balagh worker is stopped."
    if pid:
        return f"Balagh worker is already running (PID {pid})."
    if terminal_worker_running():
        raise RuntimeError(
            "A Terminal worker is already running. Stop it before starting the agent."
        )
    if (
        not loaded
        and launchctl("bootstrap", domain, str(plist)).returncode
        and not inspect(target)[0]
    ):
        raise RuntimeError("Could not load the worker agent. Check the private plist.")
    if launchctl("kickstart", target).returncode:
        raise RuntimeError("Could not start the worker. Check the private launch and worker logs.")
    _, pid = inspect(target)
    if not pid:
        raise RuntimeError(
            "The worker exited during startup. Check the private launch and worker logs."
        )
    return f"Balagh worker started (PID {pid})."


def main() -> None:
    parser = argparse.ArgumentParser(prog="balagh-worker", description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status"))
    args = parser.parse_args()
    label = "org.balagh.worker"
    plist = Path.home() / ".local/share/balagh" / f"{label}.plist"
    try:
        print(control(args.action, f"gui/{os.getuid()}", label, plist))
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
