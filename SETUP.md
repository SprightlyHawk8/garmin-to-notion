# Garmin email verification on Windows

Use this with **SprightlyHawk8/garmin-to-notion**. Keep Garmin two-factor authentication enabled. No mail access is needed. The setup script waits while you check your inbox.

## 1. Install the update

- Wait for any running sync to finish. If necessary, temporarily disable the sync under GitHub Actions.
- Commit or back up any local changes first. Extract the ZIP to a separate folder. Copy the contents inside the extracted folder, including `.github`, into `C:\Users\pcros\OneDrive\Documents\garmin-to-notion`. Accept replacements for the project files. Keep your existing `.git` directory. There is no need to edit `.env`.
- In GitHub Desktop, review the changes, especially `.github/workflows/sync.yml`. Check that no credentials or token files are staged. Commit and push to your fork's default branch. If you use a feature branch, merge it first.
- Install [Python 3.12](https://www.python.org/downloads/windows/) with the Windows launcher and [GitHub CLI](https://cli.github.com/). GitHub Desktop and GitHub CLI are separate programs. If you use winget, run these in PowerShell and reopen the terminal afterwards.

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id GitHub.cli
```

## 2. Allow this fork to save renewed sessions

1. Open [fine-grained personal access tokens](https://github.com/settings/personal-access-tokens/new). Give it a name such as Garmin session updates and set an expiry date. Set a reminder to replace it before expiry.
2. Choose SprightlyHawk8 as owner. Under **Only select repositories**, choose **garmin-to-notion** alone. Under repository permissions, grant **Secrets → Read and write**. Leave other permissions at their defaults. Generate the token.
3. Immediately paste it into [New repository secret](https://github.com/SprightlyHawk8/garmin-to-notion/settings/secrets/actions/new) as `GARMIN_SECRET_WRITER`. Keep `NOTION_TOKEN` in repository secrets. Never put tokens in Variables, chat, files in the repository, or command arguments.

GitHub allows this permission to overwrite any Actions secret in the selected repository. Use only a trusted fork and review workflow changes before merging. The workflow uses this permission to check access and update GARMIN_TOKENS. It never passes the writer token to the sync step. When replacing an expired writer, update GARMIN_SECRET_WRITER and try a new run before signing into Garmin again.

## 3. Sign in once

Double-click **setup-garmin.cmd** in the project folder. If GitHub prompts you, sign in through your browser as the fork owner. Confirm the repository name by typing YES. Enter your Garmin email and password. When the code prompt appears, check your inbox and type the new code into that same window. Hidden fields show no characters as you type. The script uploads GARMIN_TOKENS directly using GitHub CLI and removes the temporary session on exit.

The old GARMIN_EMAIL and GARMIN_PASSWORD repository secrets are unused. Remove them after confirming that no other workflows need them. Do not use old garth tokens. If an earlier run cached Garmin tokens, delete the old garmin-tokens-* caches under Actions → Caches. If you suspect access by others, revoke the old Garmin sessions before setup.

## 4. Verify and schedule

Set [TIMEZONE](https://github.com/SprightlyHawk8/garmin-to-notion/settings/variables/actions) to `America/Los_Angeles`. Keep your existing Notion connection and database settings. Open [Actions](https://github.com/SprightlyHawk8/garmin-to-notion/actions), enable the workflow if necessary, and choose **Garmin to Notion Sync → Run workflow** on the default branch. Check Run sync, Persist refreshed session, and the latest dates in Notion. Start a second fresh run after the first finishes to confirm session reuse.

The original schedule is once daily at 06:00 UTC (10 p.m. Pacific standard time or 11 p.m. daylight time the previous evening). Your computer can be off. A morning sleep record may appear at the next evening sync.

- No email during setup? Check spam and your Garmin account address. If rate limited, wait before trying again. Never put a one-time code in GitHub.
- Missing or rejected session? Check service availability. If expired or revoked, rerun setup-garmin.cmd after all runs finish. A failed session write after Garmin rotated the token can also require a fresh setup.
- Start a new workflow run instead of re-running an old job. Avoid queueing runs while one is active, because repository secrets can be read at queue time.
- For local-only sync, use the separate login in README.md. Do not copy a rotating session between machines.
