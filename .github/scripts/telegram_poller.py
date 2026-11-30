import base64
import json
import os
import time
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
ALLOWED_CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"]).strip()
GH_TOKEN = os.environ["GH_TOKEN"].strip()
OWNER = "carmelsinaitabor"

TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
GH_API = "https://api.github.com"

COMMANDS_TEXT = (
    "Active Telegram Commands:\n"
    "• /chief <repo> <task> — Open a task issue for Chief\n"
    "• /commands — List all Telegram /commands\n"
    "• /aliases — Show all saved shell/CLI aliases from README.md\n"
    "• /help — Show Chief usage & repositories"
)

DEFAULT_ALIASES_FALLBACK = (
    "devo-now — Trigger an immediate devotional pipeline run\n"
    "gh-open — List open issues/PRs via GitHub CLI\n"
    "gh-closed — List recently closed issues/PRs\n"
    "gh-resolved — Filter resolved items\n"
    "gh-stuck — Highlight stalled or open items needing triage\n"
    "gh-clean-tests — Clean up temporary test issues and branches"
)


def tg_call(method: str, params: dict | None = None) -> dict:
    url = f"{TG_API}/{method}"
    data = urllib.parse.urlencode(params).encode("utf-8") if params else None
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def gh_call(method: str, path: str, payload: dict | None = None) -> dict | list:
    url = f"{GH_API}{path}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "carmel-telegram-poller",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def extract_aliases_from_markdown(md_text: str) -> str | None:
    m = re.search(r"(?im)^##\s+Shell Aliases\s*\n(.*?)(?=^##\s+|\Z)", md_text, re.S)
    if not m:
        return None
    section = m.group(1).strip()
    fenced = re.search(r"```[a-zA-Z0-9_-]*\n(.*?)```", section, re.S)
    return (fenced.group(1) if fenced else section).strip() or None


IGNORED_ALIASES = {
    "alert", "dl", "dt", "edit", "egrep", "fgrep", "grep",
    "l", "la", "ll", "ls", "teachme",
}

ALIAS_DESCRIPTIONS = {
    "addmusic": "Update YouTube worship pool & push",
    "checkchief": "Check bot_chief runs & open triage issues",
    "checkrun": "Inspect latest devotional run status",
    "csclean": "Delete shutdown Codespaces",
    "cslist": "List active Codespaces",
    "csnuke": "Delete all Codespaces",
    "csstop": "Stop running Codespaces",
    "devo-now": "Run devotional pipeline immediately",
    "devopull": "Pull latest devotional-pipeline changes",
    "gh-closed": "List closed issues (bible_dailydevotional)",
    "gh-open": "List open issues (bible_dailydevotional)",
    "gh-resolved": "List recent PRs & closed issues",
    "mp3list": "Show 20 newest generated MP3 files",
    "readme": "Print devotional-pipeline README.md",
    "wkprev": "Preview generated sandbox week JSON",
}


def format_aliases_clean(raw_block: str) -> str:
    lines = ["Saved Shell Aliases:"]
    seen = set()
    for m in re.finditer(r"^alias\s+([a-zA-Z0-9_-]+)=", raw_block, flags=re.M):
        name = m.group(1)
        if name in IGNORED_ALIASES or name in seen:
            continue
        seen.add(name)
        desc = ALIAS_DESCRIPTIONS.get(name, "Custom shell alias")
        lines.append(f"- {name} — {desc}")
    return "\n".join(lines) if len(lines) > 1 else raw_block.strip()


def fetch_aliases_text() -> str:
    local_candidates = [
        Path(__file__).resolve().parents[2] / "README.md",
        Path.home() / "devotional-pipeline/README.md",
        Path.home() / "bot-hub/README.md",
    ]
    for p in local_candidates:
        if p.exists():
            parsed = extract_aliases_from_markdown(p.read_text(encoding="utf-8", errors="ignore"))
            if parsed:
                return format_aliases_clean(f"Aliases (from {p}):\n\n{parsed}")

    for repo in ("bot-hub", "bible_dailydevotional"):
        try:
            data = gh_call("GET", f"/repos/{OWNER}/{repo}/contents/README.md")
            if isinstance(data, dict) and data.get("content"):
                md = base64.b64decode(data["content"]).decode("utf-8", errors="ignore")
                parsed = extract_aliases_from_markdown(md)
                if parsed:
                    return format_aliases_clean(f"Aliases ({OWNER}/{repo} README.md):\n\n{parsed}")
        except Exception:
            continue

    return format_aliases_clean(f"Aliases:\n\n{DEFAULT_ALIASES_FALLBACK}")


def list_active_repos() -> list[str]:
    repos = gh_call("GET", f"/users/{OWNER}/repos?per_page=100&type=owner")
    return sorted(
        r["name"] for r in repos if not r.get("archived") and not r.get("disabled")
    )


def send_reply(chat_id: str, text: str) -> None:
    tg_call(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        },
    )


def handle_chief_command(chat_id: str, text: str) -> None:
    lines = text.strip().splitlines()
    first_line = lines[0].strip()
    extra_lines = "\n".join(lines[1:]).strip()

    parts = first_line.split(maxsplit=2)
    if len(parts) < 2 or parts[1].lower() in {"help", "?"}:
        repos = list_active_repos()
        repo_list = "\n".join(f"• {r}" for r in repos)
        send_reply(
            chat_id,
            "Usage:\n/chief <repo> <task description>\n\n"
            "Example:\n/chief bible_dailydevotional Check cover rotation\n\n"
            f"{COMMANDS_TEXT}\n\n"
            f"Available repositories:\n{repo_list}",
        )
        return

    repo = parts[1].strip()
    inline_task = parts[2].strip() if len(parts) > 2 else ""

    if not inline_task and not extra_lines:
        send_reply(
            chat_id,
            f"Missing task description.\nFormat: /chief {repo} <what you want Chief to do>",
        )
        return

    repos = list_active_repos()
    if repo not in repos:
        repo_list = ", ".join(repos)
        send_reply(
            chat_id,
            f"Repository '{repo}' not found under {OWNER}.\nValid repos: {repo_list}",
        )
        return

    title_source = inline_task or extra_lines.splitlines()[0]
    title = title_source[:120]
    full_body = f"{inline_task}\n\n{extra_lines}".strip() if inline_task and extra_lines else (inline_task or extra_lines)
    issue_body = f"{full_body}\n\n---\n_Dispatched via Carmel Bot Alerts (Telegram)_"

    issue = gh_call(
        "POST",
        f"/repos/{OWNER}/{repo}/issues",
        {"title": title, "body": issue_body},
    )
    send_reply(
        chat_id,
        f"Issue #{issue['number']} opened on {repo}:\n{issue['html_url']}",
    )


BOT_COMMANDS = [
    {"command": "chief", "description": "Open a task issue for Chief (<repo> <task>)"},
    {"command": "commands", "description": "List all active Telegram /commands"},
    {"command": "aliases", "description": "Show saved shell/CLI aliases from README.md"},
    {"command": "help", "description": "Show Chief usage and available repositories"},
]


def sync_bot_commands() -> None:
    try:
        url = f"{TG_API}/setMyCommands"
        req = urllib.request.Request(
            url,
            data=json.dumps({"commands": BOT_COMMANDS}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except Exception as exc:
        print(f"Note: setMyCommands sync skipped ({exc})")


def main() -> None:
    sync_bot_commands()
    try:
        tg_call("deleteWebhook", {"drop_pending_updates": "false"})
    except Exception:
        pass

    res = None
    for attempt in range(4):
        try:
            try:
        tg_call("deleteWebhook", {"drop_pending_updates": False})
    except Exception:
        pass
    try:
        try:
        tg_call("deleteWebhook", {"drop_pending_updates": False})
    except Exception:
        pass
    try:
        res = tg_call("getUpdates", {"timeout": 2})
    except urllib.error.HTTPError as e:
        if e.code == 409:
            print("Telegram 409 Conflict detected; waiting 4s and retrying once...")
            time.sleep(4)
            try:
                res = tg_call("getUpdates", {"timeout": 2})
            except urllib.error.HTTPError as e2:
                if e2.code == 409:
                    print("Still 409 Conflict (another poller active). Exiting cleanly.")
                    return
                raise
        else:
            raise
    except urllib.error.HTTPError as e:
        if e.code == 409:
            print("Telegram 409 Conflict detected; waiting 4s and retrying once...")
            time.sleep(4)
            try:
                res = tg_call("getUpdates", {"timeout": 2})
            except urllib.error.HTTPError as e2:
                if e2.code == 409:
                    print("Still 409 Conflict (another poller active). Exiting cleanly.")
                    return
                raise
        else:
            raise
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 409 and attempt < 3:
                print(f"getUpdates 409 Conflict (attempt {attempt + 1}/4); waiting 3s for active poller...")
                time.sleep(3)
                continue
            if exc.code == 409:
                print("getUpdates still returning 409 Conflict — another poller is actively using this bot token. Exiting cleanly.")
                return
            raise
    updates = res.get("result", [])
    if not updates:
        print("No new Telegram updates.")
        return

    max_update_id = max(u["update_id"] for u in updates)

    for upd in updates:
        msg = upd.get("message")
        if not msg:
            continue
        chat_id = str(msg.get("chat", {}).get("id", ""))
        if chat_id != ALLOWED_CHAT_ID:
            continue
        text = (msg.get("text") or "").strip()
        lowered = text.lower()
        first_token = lowered.split()[0].split("@")[0] if lowered else ""

        if first_token == "/commands" or lowered in {"commands", "list commands", "all commands"}:
            send_reply(chat_id, COMMANDS_TEXT)
        elif first_token == "/aliases" or lowered in {"aliases", "list aliases", "show aliases", "all aliases"}:
            send_reply(chat_id, fetch_aliases_text())
        elif first_token in {"/chief", "/help"}:
            try:
                handle_chief_command(chat_id, text)
            except Exception as exc:
                send_reply(chat_id, f"Failed to create issue: {exc}")

    tg_call("getUpdates", {"offset": max_update_id + 1, "timeout": 1})
    print(f"Processed {len(updates)} update(s); offset advanced to {max_update_id + 1}.")


if __name__ == "__main__":
    main()
