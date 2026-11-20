"""PreToolUse hook on the Agent tool: log every agent call, escalate only real retries.

Trimmed from github.com/edotheDev/claude-model-router. Each agent's model and effort come from
its own frontmatter (.claude/agents/*.md); this hook only steps in when a task is retried.

A retry is marked explicitly with ``[retry]`` in the description — never guessed from words like
"fix" or "update", which the original counted, so unrelated tasks with similar names (or a task
that simply succeeded twice) got escalated to Opus.

  1st [retry] of a task on a non-Opus model: same model at xhigh effort.
  2nd and later [retry]: switched to Opus. If Opus fails too, the main session does it itself.

Retries are keyed by agent type plus the description with the marker removed, per session.
Every call is logged to state/agent-log.tsv (time, type, model, effort, description).
"""
import json
import os
import re
import sys
import time

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
MARKER = re.compile(r"\[retry\]", re.I)


def agent_model(cwd: str, kind: str) -> str:
    """Model named in the agent's frontmatter, '' when none or not a file-defined agent."""
    for base in (os.path.join(cwd or ".", ".claude", "agents"), os.path.expanduser("~/.claude/agents")):
        path = os.path.join(base, kind + ".md")
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as fh:
                m = re.search(r"^model:\s*(\S+)", fh.read(4000), re.M)
            return m.group(1).lower() if m else ""
    return ""


def main() -> None:
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Agent":
        return
    inp = dict(data.get("tool_input") or {})
    kind = inp.get("subagent_type") or "general-purpose"
    desc = inp.get("description") or ""
    os.makedirs(STATE, exist_ok=True)

    model = (inp.get("model") or agent_model(data.get("cwd", ""), kind) or "inherit").lower()
    note = ""

    if MARKER.search(desc) and kind not in ("fork", "Explore"):
        key = kind + "|" + re.sub(r"\s+", " ", MARKER.sub(" ", desc.lower())).strip()
        state_file = os.path.join(STATE, "retries-%s.json" % (data.get("session_id") or "nosession"))
        try:
            with open(state_file, encoding="utf-8") as fh:
                retries = json.load(fh)
        except (OSError, ValueError):
            retries = {}
        retries[key] = retries.get(key, 0) + 1
        with open(state_file, "w", encoding="utf-8") as fh:
            json.dump(retries, fh)

        if "opus" not in model:
            if retries[key] == 1:
                inp["effort"] = "xhigh"
                note = "Retry of '%s': same model at xhigh effort. Another [retry] goes to Opus." % desc
            else:
                inp["model"] = "opus"
                inp.pop("effort", None)
                model = "opus (escalated)"
                note = ("Retry %d of '%s': escalated to Opus. If it still fails, do this part yourself "
                        "instead of delegating again." % (retries[key], desc))

    with open(os.path.join(STATE, "agent-log.tsv"), "a", encoding="utf-8") as log:
        log.write("\t".join([time.strftime("%Y-%m-%d %H:%M"), kind, model, inp.get("effort") or "-", desc]) + "\n")

    if note:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": note,
            "updatedInput": inp,
            "additionalContext": note,
        }}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 — a broken router must never block an agent call
        pass
    sys.exit(0)
