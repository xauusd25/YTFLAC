import argparse
import os
import shutil
import subprocess
import sys

from rich.console import Console

from . import __version__, DEV
from .downloader import download, DownloadError
from .metadata import apply_metadata
from .paths import download_dir

console = Console(no_color=True, highlight=False, markup=False)

LOGO = r"""██╗   ██╗████████╗███████╗██╗      █████╗  ██████╗
╚██╗ ██╔╝╚══██╔══╝██╔════╝██║     ██╔══██╗██╔════╝
 ╚████╔╝    ██║   █████╗  ██║     ███████║██║     
  ╚██╔╝     ██║   ██╔══╝  ██║     ██╔══██║██║     
   ██║      ██║   ██║     ███████╗██║  ██║╚██████╗
   ╚═╝      ╚═╝   ╚═╝     ╚══════╝╚═╝  ╚═╝ ╚═════╝"""


def clear_terminal():
    if not sys.stdout.isatty():
        return
    if os.name == "nt":
        command = ["cmd", "/c", "cls"]
    else:
        executable = shutil.which("clear")
        command = [executable] if executable else None
    if command:
        try:
            result = subprocess.run(command, stdout=sys.stdout, stderr=subprocess.DEVNULL, check=False)
            if result.returncode == 0:
                return
        except OSError:
            pass
    sys.stdout.write("\033[3J\033[2J\033[H")
    sys.stdout.flush()


def print_banner():
    clear_terminal()
    print(LOGO)
    print(f"YTFLAC v{__version__}")
    print("YouTube & YouTube Music  ->  FLAC Lossless")
    print()


def _handle(url, out_dir):
    """Download one URL and report the result."""
    console.print(f"\n> {url}")
    try:
        results = download(url, out_dir)
    except DownloadError as exc:
        console.print(f"Error: {exc}")
        return

    for path, info in results:
        if not path:
            continue
        if path.lower().endswith(".flac"):
            try:
                apply_metadata(path, info)
            except Exception as exc:
                console.print(f"  Could not tag: {exc}")
        console.print(f"  Saved: {os.path.basename(path)}")
    console.print(f"  Saved in: {out_dir}")


def run(out_dir):
    """Interactive loop: keep asking for a link, then download it."""
    while True:
        try:
            url = input("Paste a link (Ctrl+C to exit) > ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\nThanks for using YTFLAC. Bye!")
            return
        if url:
            _handle(url, out_dir)


def cmd_check(_args):
    """Verify required runtime dependencies are present."""
    import shutil as _shutil

    checks = []
    ffmpeg = _shutil.which("ffmpeg")
    checks.append(("ffmpeg", ffmpeg, "required for audio transcode + thumbnail"))
    for mod in ("yt_dlp", "mutagen", "rich", "PIL"):
        try:
            __import__(mod)
            checks.append((mod, True, "python package"))
        except ImportError:
            checks.append((mod, False, "python package"))
    all_ok = True
    for name, present, why in checks:
        if present:
            console.print(f"  OK: {name}  {why}")
        else:
            console.print(f"  Missing: {name}  ({why})")
            all_ok = False
    return 0 if all_ok else 1


def run_installer_action(action):
    """Run the native YTFLAC installer directly for update or removal."""
    if sys.platform == "win32":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if not powershell:
            print("PowerShell was not found.", file=sys.stderr)
            return 1
        env = os.environ.copy()
        env["YTF_ACTION"] = action
        command = "irm https://raw.githubusercontent.com/xauusd25/YTFLAC/main/install.ps1 | iex"
        return subprocess.run(
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            env=env,
            check=False,
        ).returncode

    installer_action = "--update" if action == "update" else "--uninstall"
    command = (
        "curl -fsSL https://raw.githubusercontent.com/xauusd25/YTFLAC/main/install.sh "
        f"| bash -s -- {installer_action}"
    )
    return subprocess.run(["bash", "-o", "pipefail", "-c", command], check=False).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ytf",
        description="Download YouTube and YouTube Music audio as FLAC.",
    )
    parser.add_argument("-o", "--output", default=None, help="output folder (default: ~/Downloads/YTFLAC)")
    parser.add_argument("--check", action="store_true", help="check required dependencies")
    parser.add_argument("-V", "--version", action="store_true", help="show version and exit")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("-U", "--update", action="store_true", help="update YTFLAC")
    actions.add_argument("-rm", "--remove", action="store_true", help="uninstall YTFLAC")
    args = parser.parse_args(argv)

    if args.version:
        print(f"YTFLAC {__version__} by {DEV}")
        return
    if args.update:
        raise SystemExit(run_installer_action("update"))
    if args.remove:
        raise SystemExit(run_installer_action("uninstall"))

    print_banner()
    if args.check:
        raise SystemExit(cmd_check(args))

    out_dir = download_dir(args.output)
    console.print(f"Downloads go to: {out_dir}")
    try:
        run(out_dir)
    except (KeyboardInterrupt, EOFError):
        console.print("\nThanks for using YTFLAC. Bye!")
        raise SystemExit(0)


if __name__ == "__main__":
    main()
