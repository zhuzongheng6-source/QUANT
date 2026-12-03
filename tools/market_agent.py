"""Control the user's local market-data LaunchAgent."""

import argparse
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

from equity_history import ROOT

LABEL = "local.quant.market-daily"
DOMAIN = f"gui/{os.getuid()}"
TARGET = DOMAIN + "/" + LABEL
PLIST = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
STATE = ROOT / "daily"


def ctl(*args, check=True):
    return subprocess.run(["/bin/launchctl", *args], check=check)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["install", "run", "status", "pause", "resume"])
    action = p.parse_args().action
    if action == "install":
        STATE.mkdir(exist_ok=True)
        cfg = dict(
            Label=LABEL,
            ProgramArguments=[
                sys.executable,
                str(Path(__file__).with_name("daily_market.py").resolve()),
            ],
            WorkingDirectory=str(Path(__file__).resolve().parents[1]),
            RunAtLoad=True,
            StartCalendarInterval=dict(Hour=7, Minute=30),
            StartInterval=3600,
            EnvironmentVariables={
                "QUANT_WORKSPACE_DIR": str(ROOT.parent.parent),
                "TZ": "Asia/Hong_Kong",
            },
            StandardOutPath=str(STATE / "agent.log"),
            StandardErrorPath=str(STATE / "agent-error.log"),
        )
        data = plistlib.dumps(cfg)
        if PLIST.exists() and PLIST.read_bytes() != data:
            raise SystemExit("已有同名配置不同，请先核对。")
        if not PLIST.exists():
            PLIST.parent.mkdir(parents=True, exist_ok=True)
            with PLIST.open("xb") as f:
                f.write(data)
        ctl("enable", TARGET)
        if subprocess.run(["launchctl", "print", TARGET], capture_output=True).returncode:
            ctl("bootstrap", DOMAIN, str(PLIST))
    elif action == "pause":
        ctl("disable", TARGET)
        ctl("bootout", TARGET, check=False)
    elif action == "resume":
        ctl("enable", TARGET)
        ctl("bootstrap", DOMAIN, str(PLIST))
    elif action == "run":
        ctl("kickstart", TARGET)
    else:
        print(
            (STATE / "status.json").read_text() if (STATE / "status.json").exists() else "尚未同步"
        )
        ctl("print", TARGET, check=False)


if __name__ == "__main__":
    main()
