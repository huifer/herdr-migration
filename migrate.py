#!/usr/bin/env python3
"""
herdr-migrate — migrate Herdr TUI sessions to the Herdr desktop app
herdr-migrate — 把 Herdr TUI 的会话迁移到 Herdr 桌面版

How it works / 工作原理:
  1. Capture the TUI runtime state via `herdr api snapshot`
     (workspaces / tabs / panes / layouts).
     通过 `herdr api snapshot` 抓取 TUI 运行时状态。
  2. Rebuild each workspace in the desktop app:
       `herdr-app do space.new --tab ...` -> `tab.new` -> `pane.split`
     在桌面版里逐个重建 workspace。
  3. Resume each agent's own conversation:
       pi     -> pi --session <jsonl path recorded in the snapshot>
       claude -> claude --continue
     用 agent 自己的会话文件续接上下文。
  4. Dry-run by default; `--apply` executes.
     默认 dry-run 只看计划，`--apply` 才执行。
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

SNAPSHOT_CACHE = Path.home() / ".config/herdr-migration/tui-snapshot.json"

# ---------------------------------------------------------------- i18n ----

def detect_lang() -> str:
    loc = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower()
    return "zh" if loc.startswith("zh") else "en"


T = {
    "help_snapshot": {
        "en": "reuse a snapshot file instead of capturing a fresh one",
        "zh": "使用现成的 snapshot 文件，而不是现场抓取",
    },
    "help_only": {
        "en": "only workspaces whose label contains this substring",
        "zh": "只处理 label 包含该子串的 workspace",
    },
    "help_exact": {
        "en": "make --only an exact match (e.g. 'aff' vs 'aff JSON-LD prep')",
        "zh": "--only 改为精确匹配（避免 'aff' 撞上 'aff JSON-LD 上线预备'）",
    },
    "help_apply": {
        "en": "actually create spaces/tabs/panes (default: dry-run)",
        "zh": "真正创建 space/tab/pane（默认 dry-run 只看计划）",
    },
    "help_yes": {
        "en": "skip the confirmation prompt with --apply",
        "zh": "--apply 时跳过确认提示",
    },
    "help_list": {
        "en": "list workspaces found in the snapshot and exit",
        "zh": "列出 snapshot 里的 workspace 然后退出",
    },
    "help_lang": {
        "en": "output language: en | zh (default: from $LANG)",
        "zh": "输出语言：en | zh（默认跟随 $LANG）",
    },
    "fetching": {
        "en": "Capturing TUI snapshot via `herdr api snapshot` -> {path}",
        "zh": "正在通过 `herdr api snapshot` 抓取 TUI 状态 -> {path}",
    },
    "err_no_herdr": {
        "en": "`herdr` CLI not found.\nInstall the Herdr TUI (https://herdr.dev) and make sure its server is running: `herdr status`.",
        "zh": "找不到 `herdr` 命令。\n请先安装 Herdr TUI（https://herdr.dev）并确认其 server 在运行：`herdr status`。",
    },
    "err_snapshot": {
        "en": "Failed to capture snapshot: {msg}",
        "zh": "抓取 snapshot 失败：{msg}",
    },
    "err_snapshot_file": {
        "en": "Cannot read snapshot file: {path}",
        "zh": "无法读取 snapshot 文件：{path}",
    },
    "err_no_app": {
        "en": "`herdr-app` not found.\nInstall the Herdr desktop app first (https://herdr.dev), then re-run.",
        "zh": "找不到 `herdr-app`。\n请先安装 Herdr 桌面版（https://herdr.dev）再运行。",
    },
    "no_match": {"en": "No matching workspace.", "zh": "没有匹配的 workspace。"},
    "plan_title": {
        "en": "# Migration plan (TUI -> desktop app)\n",
        "zh": "# 迁移计划（TUI -> 桌面版）\n",
    },
    "space_line": {
        "en": "\n## space: {label}  ({tabs} tabs, {panes} panes, {working} agent(s) working)\n",
        "zh": "\n## space：{label}（{tabs} 个 tab / {panes} 个 pane，{working} 个 agent 正在 working）\n",
    },
    "tab_line": {"en": "\n### tab: {label}", "zh": "\n### tab：{label}"},
    "pane_line": {
        "en": "  - [{mark}] cwd={cwd}  agent={agent} ({status})",
        "zh": "  - [{mark}] cwd={cwd}  agent={agent}（{status}）",
    },
    "argv_line": {"en": "      argv: {argv}   # {note}", "zh": "      argv：{argv}   # {note}"},
    "shell": {"en": "(shell)", "zh": "（shell）"},
    "plain_shell": {"en": "plain shell", "zh": "普通 shell"},
    "resume_pi": {"en": "resume pi session {path}", "zh": "恢复 pi 会话 {path}"},
    "new_pi": {
        "en": "new pi session (no path recorded in snapshot)",
        "zh": "新 pi 会话（snapshot 里没有记录路径）",
    },
    "resume_claude": {
        "en": "claude --continue (most recent session for this cwd; pick manually if several)",
        "zh": "claude --continue（同目录最近会话；同目录多会话时需人工确认）",
    },
    "other_agent": {"en": "agent={agent}", "zh": "agent={agent}"},
    "dryrun_hint": {
        "en": "\n(Plan only. Re-run with --apply to execute. Try one workspace first: --only <name>)",
        "zh": "\n（以上是计划。加 --apply 执行；建议先用 --only <项目名> 单独试一个）",
    },
    "confirm": {
        "en": "About to create {n} space(s) in the desktop app. Continue? [y/N] ",
        "zh": "即将在桌面版里创建 {n} 个 space，继续吗？[y/N] ",
    },
    "aborted": {"en": "Aborted.", "zh": "已取消。"},
    "done": {"en": "Done. Verify with `herdr-app ls`.", "zh": "完成。用 `herdr-app ls` 检查结果。"},
    "no_tabs": {"en": "  (no tabs, skipping)", "zh": "  （无 tab，跳过）"},
    "space_new_failed": {"en": "  space.new failed: {msg}", "zh": "  space.new 失败：{msg}"},
    "split_failed": {"en": "    split failed: {msg}", "zh": "    split 失败：{msg}"},
    "tab_new_failed": {"en": "  tab '{label}' creation failed: {msg}", "zh": "  tab “{label}” 创建失败：{msg}"},
    "list_title": {"en": "# Workspaces in TUI snapshot\n", "zh": "# TUI snapshot 里的 workspace\n"},
    "list_line": {
        "en": "  {label:<30} {tabs} tabs / {panes} panes {extra}",
        "zh": "  {label:<30} {tabs} tab / {panes} pane {extra}",
    },
    "list_working": {"en": "[working]", "zh": "[working]"},
    "list_in_app": {"en": "(already in desktop app)", "zh": "（已在桌面版）"},
    "err_desktop_ls": {
        "en": "Could not query the desktop app (`herdr-app ls`).",
        "zh": "无法查询桌面版（`herdr-app ls`）。",
    },
}


class I18N:
    def __init__(self, lang: str):
        self.lang = lang

    def __call__(self, key: str, **kw) -> str:
        return T[key][self.lang].format(**kw)


t: I18N  # set in main()

# ------------------------------------------------------------- discovery --

def find_binary(name: str, extra: list[Path]) -> str | None:
    p = shutil.which(name)
    if p:
        return p
    for cand in extra:
        if cand.exists():
            return str(cand)
    return None


_HERDR_APP_CANDIDATES = [
    Path.home() / ".local/bin/herdr-app",
    Path("/opt/homebrew/bin/herdr-app"),
    Path("/usr/local/bin/herdr-app"),
]


def herdr_app_bin() -> str:
    b = find_binary("herdr-app", _HERDR_APP_CANDIDATES)
    if not b:
        print(t("err_no_app"), file=sys.stderr)
        raise SystemExit(1)
    return b


def app_do(args: list[str]) -> dict:
    r = subprocess.run([herdr_app_bin(), "do", *args], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"error": r.stdout.strip() or r.stderr.strip()}


def pane_of_terminal(terminal: str, cache: dict | None = None) -> str | None:
    """terminal id (t3) -> pane id (p...); space.new/tab.new only return a terminal id."""
    r = subprocess.run([herdr_app_bin(), "ls"], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    for s in d.get("spaces", []):
        for tab in s.get("tabs", []):
            for tm in tab.get("terminals", []):
                if cache is not None:
                    cache[tm["terminal"]] = tm["pane"]
                if tm["terminal"] == terminal:
                    return tm["pane"]
    return None


def desktop_space_names() -> set[str]:
    r = subprocess.run([herdr_app_bin(), "ls"], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return set()
    return {s.get("name") or "" for s in d.get("spaces", [])}


# -------------------------------------------------------------- snapshot --

def load_snapshot(path: str | None) -> dict:
    p = Path(path).expanduser() if path else SNAPSHOT_CACHE
    if p.exists():
        try:
            return json.loads(p.read_text())["result"]["snapshot"]
        except Exception:
            print(t("err_snapshot_file", path=p), file=sys.stderr)
            raise SystemExit(1)
    herdr = shutil.which("herdr")
    if not herdr:
        print(t("err_no_herdr"), file=sys.stderr)
        raise SystemExit(1)
    print(t("fetching", path=p))
    r = subprocess.run([herdr, "api", "snapshot"], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        print(t("err_snapshot", msg=(r.stderr.strip() or "empty output")), file=sys.stderr)
        raise SystemExit(1)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(r.stdout)
    try:
        return json.loads(r.stdout)["result"]["snapshot"]
    except Exception as e:
        print(t("err_snapshot", msg=str(e)), file=sys.stderr)
        raise SystemExit(1)


# ------------------------------------------------------------------ plan --

def resume_argv(pane: dict) -> tuple[list[str] | None, str]:
    """Return (argv, note). argv=None means a plain shell."""
    agent = pane.get("agent")
    if not agent:
        return None, t("plain_shell")
    if agent == "pi":
        sess = (pane.get("agent_session") or {}).get("value")
        if sess:
            return ["pi", "--session", sess], t("resume_pi", path=sess)
        return ["pi"], t("new_pi")
    if agent == "claude":
        return ["claude", "--continue"], t("resume_claude")
    return [agent], t("other_agent", agent=agent)


def build_plan(snap: dict, only: str | None) -> list[dict]:
    panes_by_tab: dict[str, list[dict]] = {}
    for p in snap["panes"]:
        panes_by_tab.setdefault(p["tab_id"], []).append(p)

    lay_by_tab = {l["tab_id"]: l for l in snap["layouts"]}

    plan = []
    for w in snap["workspaces"]:
        label = w.get("label") or "untitled"
        if only and only not in label:
            continue
        tabs = [x for x in snap["tabs"] if x["workspace_id"] == w["workspace_id"]]
        tabs.sort(key=lambda x: x.get("number") or 0)
        ws = {"label": label, "tabs": []}
        for tab in tabs:
            panes = panes_by_tab.get(tab["tab_id"], [])
            lay = lay_by_tab.get(tab["tab_id"])
            lay_panes = lay["panes"] if lay else []
            directions: dict[str, str] = {}
            if lay and lay.get("splits"):
                for pn in lay_panes[1:]:
                    d = next((sp["direction"] for sp in lay["splits"]
                              if sp["rect"]["x"] <= pn["rect"]["x"] and sp["rect"]["y"] <= pn["rect"]["y"]
                              and sp["rect"]["x"] + sp["rect"]["width"] >= pn["rect"]["x"] + pn["rect"]["width"]
                              and sp["rect"]["y"] + sp["rect"]["height"] >= pn["rect"]["y"] + pn["rect"]["height"]),
                             "right")
                    directions[pn["pane_id"]] = d
            entry = {"label": (tab.get("label") or "").strip() or f"tab {tab.get('number', '')}",
                     "panes": []}
            for i, p in enumerate(panes):
                argv, note = resume_argv(p)
                entry["panes"].append({
                    "cwd": p.get("cwd") or p.get("foreground_cwd") or str(Path.home()),
                    "agent": p.get("agent"),
                    "status": p.get("agent_status"),
                    "argv": argv,
                    "note": note,
                    "direction": directions.get(p["pane_id"], "right"),
                    "first": i == 0,
                })
            ws["tabs"].append(entry)
        plan.append(ws)
    return plan


def render(plan: list[dict]) -> str:
    out = [t("plan_title")]
    for ws in plan:
        working = sum(1 for x in ws["tabs"] for p in x["panes"] if p["status"] == "working")
        out.append(t("space_line", label=ws["label"], tabs=len(ws["tabs"]),
                     panes=sum(len(x["panes"]) for x in ws["tabs"]), working=working))
        for tab in ws["tabs"]:
            out.append(t("tab_line", label=tab["label"]))
            for p in tab["panes"]:
                mark = "first" if p["first"] else f"split:{p['direction']}"
                argv = " ".join(shlex.quote(a) for a in p["argv"]) if p["argv"] else t("shell")
                out.append(t("pane_line", mark=mark, cwd=p["cwd"],
                             agent=p["agent"] or "shell", status=p["status"] or "-"))
                out.append(t("argv_line", argv=argv, note=p["note"]))
    return "\n".join(out)


# ----------------------------------------------------------------- apply --

def run_split(p: dict, target_pane: str, pane_map: dict) -> str | None:
    args = ["pane.split", "--direction", p["direction"], "--pane", target_pane]
    if p["argv"]:
        args += ["--argv", json.dumps(p["argv"])]
    r = app_do(args)
    if "error" in r:
        print(t("split_failed", msg=r["error"]))
        return target_pane
    return r.get("pane") or pane_of_terminal(r.get("terminal", ""), pane_map)


def apply(plan: list[dict]) -> None:
    for ws in plan:
        print(f"== space: {ws['label']}")
        if not ws["tabs"]:
            print(t("no_tabs"))
            continue
        t0, p0 = ws["tabs"][0], ws["tabs"][0]["panes"][0]
        # The first tab is created by space.new --tab so no leftover default tab.
        args = ["space.new", "--name", ws["label"], "--tab", t0["label"],
                "--folder", p0["cwd"], "--focus", "false"]
        if p0["argv"]:
            args += ["--argv", json.dumps(p0["argv"])]
        r = app_do(args)
        if "error" in r:
            print(t("space_new_failed", msg=r["error"]))
            continue
        space_id = r["space"]
        pane_map: dict = {}
        created = r.get("pane") or pane_of_terminal(r.get("terminal", ""), pane_map)
        print(f"  space id: {space_id}  tab '{t0['label']}' -> {r['tab']}")
        for p in t0["panes"][1:]:
            created = run_split(p, created, pane_map)
            print(f"    split({p['direction']}) -> pane {created}  agent={p['agent'] or 'shell'}")
        for tab in ws["tabs"][1:]:
            p0 = tab["panes"][0]
            args = ["tab.new", "--name", tab["label"], "--space", space_id,
                    "--folder", p0["cwd"], "--focus", "false"]
            if p0["argv"]:
                args += ["--argv", json.dumps(p0["argv"])]
            r = app_do(args)
            if "error" in r:
                print(t("tab_new_failed", label=tab["label"], msg=r["error"]))
                continue
            created = r.get("pane") or pane_of_terminal(r.get("terminal", ""), pane_map)
            print(f"  tab '{tab['label']}' -> {r['tab']}")
            for p in tab["panes"][1:]:
                created = run_split(p, created, pane_map)
                print(f"    split({p['direction']}) -> pane {created}  agent={p['agent'] or 'shell'}")
        print()


# ------------------------------------------------------------------ list --

def list_workspaces(snap: dict) -> None:
    print(t("list_title"))
    in_app = desktop_space_names()
    panes_by_tab: dict[str, int] = {}
    for p in snap["panes"]:
        panes_by_tab[p["tab_id"]] = panes_by_tab.get(p["tab_id"], 0) + 1
    for w in snap["workspaces"]:
        tabs = [x for x in snap["tabs"] if x["workspace_id"] == w["workspace_id"]]
        n_panes = sum(panes_by_tab.get(x["tab_id"], 0) for x in tabs)
        extra = []
        if w.get("agent_status") == "working":
            extra.append(t("list_working"))
        if w["label"] in in_app:
            extra.append(t("list_in_app"))
        print(t("list_line", label=w["label"], tabs=len(tabs), panes=n_panes,
                extra=" ".join(extra)))


# ------------------------------------------------------------------ main --

def main():
    global t
    # pre-scan --lang so help texts can be localized too
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=["en", "zh"], default=detect_lang())
    t = I18N(pre.parse_known_args()[0].lang)

    ap = argparse.ArgumentParser(
        prog="herdr-migrate",
        description="Migrate Herdr TUI sessions to the Herdr desktop app / 把 Herdr TUI 会话迁移到桌面版")
    ap.add_argument("--snapshot", default=None, help=t("help_snapshot"))
    ap.add_argument("--only", default=None, help=t("help_only"))
    ap.add_argument("--exact", action="store_true", help=t("help_exact"))
    ap.add_argument("--apply", action="store_true", help=t("help_apply"))
    ap.add_argument("--yes", action="store_true", help=t("help_yes"))
    ap.add_argument("--list", action="store_true", help=t("help_list"))
    ap.add_argument("--lang", choices=["en", "zh"], default=t.lang, help=t("help_lang"))
    args = ap.parse_args()
    t = I18N(args.lang)

    snap = load_snapshot(args.snapshot)

    if args.list:
        list_workspaces(snap)
        return

    only = args.only
    if args.exact and only:
        snap["workspaces"] = [w for w in snap["workspaces"] if w["label"] == only]
        keep_ws = {w["workspace_id"] for w in snap["workspaces"]}
        snap["tabs"] = [x for x in snap["tabs"] if x["workspace_id"] in keep_ws]
        keep_tb = {x["tab_id"] for x in snap["tabs"]}
        snap["panes"] = [p for p in snap["panes"] if p["tab_id"] in keep_tb]
        snap["layouts"] = [l for l in snap["layouts"] if l["tab_id"] in keep_tb]
        only = None

    plan = build_plan(snap, only)
    if not plan:
        print(t("no_match"))
        return

    if args.apply:
        if sys.stdin.isatty() and not args.yes:
            if input(t("confirm", n=len(plan))).strip().lower() not in ("y", "yes"):
                print(t("aborted"))
                return
        apply(plan)
        print(t("done"))
    else:
        print(render(plan))
        print(t("dryrun_hint"))


if __name__ == "__main__":
    main()
