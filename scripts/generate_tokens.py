"""Interactive Garmin sign-in and GitHub Actions session persistence."""
import argparse
import base64
import getpass
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

FILENAME = "garmin_tokens.json"


def validate(data):
    payload = json.loads(data)
    if not isinstance(payload, dict) or not payload or "oauth1" in payload:
        raise ValueError("Invalid session")
    return data


def upload(repo, data, attempts=1):
    encoded = base64.b64encode(validate(data))
    for attempt in range(attempts):
        if attempt:
            time.sleep(3 * attempt)
        result = subprocess.run(
            ["gh", "secret", "set", "GARMIN_TOKENS", "--repo", repo],
            input=encoded, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if result.returncode == 0:
            print("Saved GARMIN_TOKENS to", repo)
            return
    raise SystemExit("Unable to write GARMIN_TOKENS. Check GitHub Secrets write access and repeat setup.")


def sign_in(folder):
    from garminconnect import Garmin
    previous = logging.root.manager.disable
    email = input("Garmin Connect email: ").strip()
    password = getpass.getpass("Garmin password (hidden): ")
    if not email or not password:
        raise SystemExit("Email and password are required.")
    client = Garmin(email=email, password=password,
                    prompt_mfa=lambda: getpass.getpass("Enter the code Garmin just emailed you (hidden): ").strip())
    print("Contacting Garmin. Wait for the email code if prompted.")
    logging.disable(logging.CRITICAL)
    try:
        client.login(str(folder))
    finally:
        logging.disable(previous)
    return validate((folder / FILENAME).read_bytes())


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--repo", help="GitHub owner/repository for interactive setup")
    mode.add_argument("--local", action="store_true", help="Separate local session")
    mode.add_argument("--restore", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.restore or args.save:
        path = Path(os.environ["GARMIN_TOKENSTORE"]) / FILENAME
        if args.save and not path.exists():
            return
        if args.restore:
            if not os.environ.get("GARMIN_TOKENS"):
                raise SystemExit("Missing GARMIN_TOKENS. Run setup-garmin.cmd on Windows.")
            data = validate(base64.b64decode(os.environ["GARMIN_TOKENS"], validate=True))
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open("xb") as file:
                path.chmod(0o600)
                file.write(data)
        else:
            data = validate(path.read_bytes())
            if base64.b64encode(data).decode() != os.environ["GARMIN_TOKENS"]:
                upload(os.environ["GITHUB_REPOSITORY"], data, attempts=3)
        return
    if os.getenv("GITHUB_ACTIONS"):
        raise SystemExit("Interactive login must be run locally.")
    if args.local:
        folder = Path(os.getenv("GARMIN_TOKENSTORE", "~/.garmin-notion-local")).expanduser()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            sign_in(Path(temp))
            (Path(temp) / FILENAME).replace(folder / FILENAME)
        print("Saved a separate local session.")
        return
    subprocess.run(["gh", "auth", "status"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if input(f"Save Garmin access to {args.repo}? Type YES: ").strip() != "YES":
        raise SystemExit("Cancelled.")
    with tempfile.TemporaryDirectory() as temp:
        upload(args.repo, sign_in(Path(temp)))


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, subprocess.CalledProcessError):
        sys.exit("Check that GitHub CLI is installed, gh auth login succeeded and the session file exists.")
    except Exception as error:
        sys.exit(f"Garmin session operation failed ({type(error).__name__}). Check login, network and setup instructions.")
