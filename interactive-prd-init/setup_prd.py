"""Plan an interactive PRD workspace or initialize one with a project-local handoff."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parent.parent / "interactive-prd" / "assets" / "workspace.py"
ADAPTER = runpy.run_path(str(Path(__file__).with_name("onboarding.py")))
BEGIN = "<!-- interactive-prd:begin -->"
END = "<!-- interactive-prd:end -->"
DESIGNS = {
    "html": "只维护 HTML 原型",
    "reference": "画板仅供参考，原型迭代时不改画板",
    "first": "首版先设计画板再做 HTML，后续默认维护 HTML",
    "sync": ("持续共同维护画板、HTML 原型和 PRD。每次处理需求先核对画板影响，"
             "涉及页面、布局、文案、控件或可见状态时，同轮更新并核对对应画板和原型。"
             "交付时说明已同步的页面、无需改图的原因或未同步项。用户明确变更约定前持续执行"),
}
DATABASE = "requirements/prd.sqlite"
RESERVED = ("project.json", "prd.html", DATABASE, "runtime", "启动交互式PRD.cmd",
            "decisions/index.json", "versions/history.json", "prototype/data/prd-pack.js",
            "prototype/data/prd-versions.js")


def inspect(project):
    if not project.is_dir():
        raise ValueError("请指定已有的项目根目录。")
    direct = (project / DATABASE).exists() or (project.name.lower() == "prd"
              and (project / "project.json").exists())
    root = project if direct else project / "prd"
    if project.name.lower() == "prd" and not direct:
        raise ValueError("请从上级项目目录接入，避免重复创建 prd/prd。")
    rules_dir = root if any((root / f).exists() for f in ("AGENT.md", "AGENTS.md")) else root.parent
    singular, plural = rules_dir / "AGENT.md", rules_dir / "AGENTS.md"
    rules = singular if singular.exists() and not plural.exists() else plural
    if rules.resolve() != rules or root.resolve() != root:
        raise ValueError("规则文件或 prd 指向其他位置，请先核对路径。")
    for name in ("", "requirements", "decisions", "versions", "exports", "prototype",
                 "prototype/assets", "prototype/css", "prototype/js", "prototype/data"):
        path = root / name
        if path.resolve() != path or (path.exists() and not path.is_dir()):
            raise ValueError(f"工作区路径冲突 {path}")
    conflicts = [name for name in RESERVED if (root / name).exists()]
    conflicts.extend(p.relative_to(root).as_posix() for p in (root / "requirements").glob("*.json"))
    entry = root / "prototype/index.html"
    if entry.resolve() != entry or (entry.exists() and not entry.is_file()):
        raise ValueError(f"原型入口路径冲突 {entry}")
    if rules.exists() and not rules.is_file():
        raise ValueError(f"规则路径不是文件 {rules}")
    has_record = rules.exists() and BEGIN.encode() in rules.read_bytes()
    existing = all((root / name).is_file() for name in (
        "project.json", DATABASE, "runtime/workspace.py", "prd.html", "prototype/index.html"))
    mode = "维护" if existing else "核对冲突" if conflicts or has_record else "接入已有页面" if entry.exists() else "新建"
    release = BASE.with_name("portable.py")
    available = BASE.is_file() and release.is_file()
    runtime = None
    if available:
        assets = runpy.run_path(str(BASE))["ASSETS"]
        available = all(BASE.with_name(name).is_file() for name in assets)
        if existing:
            runtime = runpy.run_path(str(release))["status"](root)
    return dict(mode=mode, workspace=str(root), rules=str(rules), rulesExist=rules.exists(),
                hasRecord=has_record, existingPaths=conflicts,
                prototype=str(entry), keepEntry=entry.exists(), database=str(root / DATABASE),
                templateAvailable=available, runtime=runtime)


def literal(value):
    if not value or not value.strip() or any(ch in value for ch in "\r\n`<>") or len(value.splitlines()) != 1:
        raise ValueError("请使用单行、非空的资料定位或范围，勿包含尖括号或反引号。")
    return "`" + value.strip() + "`"


BOARD_PREFIX = "- 画板约定 · "
# Existing installations used a single generated bullet with no prefix.
OLD_BOARD_LINES = ("- 只维护 HTML 原型。", "- 画板仅供参考，原型迭代时不改画板。画板为 ",
                   "- 首版先设计画板再做 HTML，后续默认维护 HTML。画板为 ",
                   "- 持续共同维护画板和 HTML，视觉改动核对两端并说明未同步项。画板为 ")


def handoff(args, *, local=False):
    if not re.fullmatch("[a-z][a-z0-9-]{0,79}", args.id):
        raise ValueError("项目编号无效。")
    if args.design is None:
        if args.board is None:
            raise ValueError("请指定 --board 或明确使用 --design html。")
        args.design = "sync"
    if (args.design == "html") != (args.board is None):
        raise ValueError("纯 HTML 无需画板，其他模式请用 --board 指定画板位置和范围。")
    design = DESIGNS[args.design]
    if args.board is not None:
        design += "。画板为 " + literal(args.board)
    line = BOARD_PREFIX + design + "。"
    if args.action == "board":
        return f"{BEGIN}\n## 交互式 PRD\n\n{line}\n{END}"
    prefix = "" if local else "prd/"
    location = "当前目录" if local else "`prd/`"
    return f"""{BEGIN}
## 交互式 PRD

- 本项目已接入 `interactive-prd`，编号 {literal(args.id)}。继续维护时读取 [项目配置]({prefix}project.json)，使用项目的 [运行文件]({prefix}runtime/)，不要重复初始化。
- 需求依据为 {literal(args.source)}。首轮范围为 {literal(args.scope)}。依据与范围不代表已验收，查当前控件、日志及实测结果。
{line}
- [交互式 PRD]({prefix}prd.html) · [独立原型]({prefix}prototype/index.html) · [项目决定索引]({prefix}decisions/index.json)。离线阅读可直接打开，保存到项目用 `{prefix}启动交互式PRD.cmd` 或 `python -I -B -X utf8 {prefix}runtime/harness.py`。
- 本项目的 PRD 主库是 `{prefix}requirements/prd.sqlite`。使用本项目的 `{prefix}runtime/workspace.py` 维护资料，保留基线和版本。业务数据使用示例，禁止把其他项目或正式业务库当作需求库。
- 在{location}运行 `python -I -B -X utf8 runtime/review.py --strict` 检查缺口。按项目实际决定维护 `{prefix}decisions/domain.json`，草稿不可自动确认。画板工具不可用时先重试，再提醒用户打开对应文件或重连。
- 评审时只分析。明确要求修改后，同步原型、说明、控件关系、依据和项目日志。在{location}运行 `python -I -B -X utf8 runtime/pack.py` 和 `python -I -B -X utf8 runtime/workspace.py check`，验证实际操作与控件逻辑。用户主动新建版本才重新计数。
{END}"""


def merge(previous, block, *, board_only=False):
    text = previous.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    block = block.replace("\n", newline)
    if BEGIN not in text and END not in text:
        gap = "" if not text or text.endswith(newline * 2) else newline if text.endswith(newline) else newline * 2
        return (text + gap + block + newline).encode("utf-8")
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) >= text.index(END):
        raise ValueError("规则文件的 PRD 区块标记不完整或重复，请先核对。")
    start, stop = text.index(BEGIN), text.index(END) + len(END)
    if (start and text[start-1] not in "\n\ufeff") or text[stop:stop+1] not in ("", "\n", "\r"):
        raise ValueError("规则区块标记必须独占一行。")
    if board_only:
        # Keep other handoff content (including local edits) byte-for-byte.
        line = next(item for item in block.splitlines() if item.startswith(BOARD_PREFIX))
        old = text[start:stop]
        lines = old.splitlines(keepends=True)
        matches = [i for i, item in enumerate(lines) if item.startswith((BOARD_PREFIX, *OLD_BOARD_LINES))]
        if len(matches) > 1:
            raise ValueError("发现多条画板约定，请先核对后再更新。")
        if matches:
            i = matches[0]
            lines[i] = line + ("\r\n" if lines[i].endswith("\r\n") else "\n")
        else:
            lines.insert(-1, line + newline)
        block = "".join(lines)
    return (text[:start] + block + text[stop:]).encode("utf-8")


def publish(path, before, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(content)
    draft = Path(temp.name)
    try:
        if path.resolve() != path or (path.read_bytes() if path.exists() else None) != before:
            raise ValueError("规则文件已变化，请核对后使用 record 补写。")
        if before == content:
            return
        if before is not None:
            draft.chmod(path.stat().st_mode)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "init", "record", "board"):
        cmd = commands.add_parser(action)
        cmd.add_argument("project", type=Path, help="项目根目录，不带末尾 prd/")
        if action == "plan":
            continue
        cmd.add_argument("--id", required=True)
        if action != "board":
            cmd.add_argument("--source", required=True)
            cmd.add_argument("--scope", required=True)
        cmd.add_argument("--design", choices=DESIGNS, help="指定画板时默认 sync，仅在用户明确限制时选择 reference 或 first")
        cmd.add_argument("--board", help="已确认的设计工具、文件或节点、页面范围")
        if action == "init":
            cmd.add_argument("--title", required=True)
            cmd.add_argument("--seed", type=Path)
            cmd.add_argument("--objects")
            adapter = cmd.add_mutually_exclusive_group()
            adapter.add_argument("--records", type=Path, help="经核对的状态及记录样例 JSON")
            adapter.add_argument("--attach", type=Path, help="待接入的静态 HTML 文件")
    args = parser.parse_args()
    project = args.project.resolve()
    plan = inspect(project)
    if args.action == "plan":
        plan.update(ADAPTER["discover"](project))
        plan["createsLog"] = (plan["mode"] in ("新建", "接入已有页面") and
                              not (Path(plan["workspace"]) / "prototype/doc/开发日志/每日需求改动记录.md").exists())
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    rules, root = Path(plan["rules"]), Path(plan["workspace"])
    before = rules.read_bytes() if rules.exists() else None
    block = handoff(args, local=rules.parent == root)
    updated = merge(before or b"", block, board_only=args.action == "board")
    if args.action != "init":
        if plan["mode"] != "维护" or json.loads((root / "project.json").read_text(encoding="utf-8-sig"))["id"] != args.id:
            raise ValueError("工作区不完整或项目编号不匹配，未修改规则。")
    if args.action == "board":
        publish(rules, before, updated)
        print(f"画板约定已核对 {rules}")
        return
    if not plan["templateAvailable"]:
        raise ValueError("同级 interactive-prd/assets 基座不完整，请一起安装两个 Skill。")
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(BASE)]
    if args.action == "init":
        if args.seed:
            supplied = json.loads(args.seed.read_text(encoding="utf-8-sig"))
            if not isinstance(supplied,dict) or supplied.get("id") != args.id or not supplied.get("version"):
                raise ValueError("初始资料必须与项目编号一致且指定版本")
            if any(supplied.get(k) for k in ("editions","base","history","revision","activities")):
                raise ValueError("已有历史资料请按恢复流程处理")
            ws = runpy.run_path(str(BASE))
            ws['validate_graph'](supplied.get('structure',dict(controls=[],interactions=[],flows=[])))
            ws['validate_notes'](supplied.get('items',{}))
        if root == project:
            raise ValueError("已有 PRD 工作区，请勿重复初始化。")
        if plan["mode"] not in ("新建", "接入已有页面"):
            raise ValueError("已有 PRD 资料或接入标记。先核对工作区，禁止重新初始化。")
        prepared = ADAPTER["prepare"](args, root, BASE)
        if plan["keepEntry"] and not prepared:
            # The shared installer packs after writing SQLite. Detect incompatible old pages first.
            pack = runpy.run_path(str(BASE.with_name("pack.py")), init_globals={"PROJECT_ROOT": root})
            html = Path(plan["prototype"]).read_text(encoding="utf-8-sig")
            try:
                pack["Page"](html).build()
            except FileNotFoundError as exc:
                # The installer supplies its own bridge before publishing.
                if exc.filename != str(root / "runtime/bridge.js"):
                    raise
        command += ["init", str(project), "--id", args.id, "--title", args.title]
        if args.objects:
            groups = json.loads(args.objects)
            if not isinstance(groups, dict) or any(not re.fullmatch("[a-z][a-z0-9-]{0,49}", k)
                    or not isinstance(v, list) or any(not isinstance(pref, str) for pref in v)
                    for k, v in groups.items()):
                raise ValueError("对象分组格式不正确")
            command += ["--objects", args.objects]

        def execute(seed):
            subprocess.run(command + (["--seed", str(seed.resolve())] if seed else []), check=True)

        ADAPTER["init_files"](root, args, prepared, publish, execute)
    else:
        subprocess.run(command + ["--root", str(root), "check"], check=True)
    publish(rules, before, updated)
    print(f"项目规则已核对 {rules}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
