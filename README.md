# Interactive PRD Skill · 交互式需求文档

把可以操作的 HTML 原型、控件说明、数据流和验收条件放在同一页。操作原型时，右侧同步显示对应控件的说明。点「完整 PRD」可单独阅读和搜索当前需求。选中控件或框选区域，把引用复制给 Codex 等 Agent，沿相关页面一起核对需求。对话在原来的 Agent 中进行。

| 什么时候用 | Skill | 可以这样说 |
| --- | --- | --- |
| 首次接入 | [interactive-prd-init](interactive-prd-init/SKILL.md) | 先看已有 PRD 和原型，给我目录方案，确认是否一起维护画板，再搭建可操作的页面。 |
| 持续迭代 | [interactive-prd](interactive-prd/SKILL.md) | 从这个控件反查受影响的页面。先讨论，决定后同步原型、说明和验收。 |

[为什么做交互式 PRD](interactive-prd/README.md) · [项目资料与控件示例](interactive-prd/SKILL.md#一条控件关系的最小示例)

## 安装

下载或克隆 [interactive-prd-skill](https://github.com/Ace199/interactive-prd-skill)，在仓库根目录用 Python 3.9+ 执行。脚本使用标准库，按清单安装两个同级 Skill。将示例路径换成你的项目目录。若直接在 Codex 打开项目的 `prd`，就把路径设为这个目录下的 `.agents/skills`。

```powershell
python -I -B -X utf8 install.py --dest "D:/Projects/Sample/prd/.agents/skills"
python -I -B -X utf8 install.py --dest "D:/Projects/Sample/prd/.agents/skills" --check
```

所有项目共用时，把目标改成用户目录下的 `.agents/skills`。同一环境选择一个范围，避免出现两套同名 Skill。也可直接让 Agent 读取本仓库内对应的 `SKILL.md`。已有安装存在差异时默认停止，确认备份后加 `--update` 更新工具。此操作保留项目自己的运行文件。

## 从需求到交付

`plan` 会查找本地资料。用户确认目录与画板后，可从文字需求提炼样例，选择 `--records` 生成列表、组合筛选和编辑弹窗。已有静态页面可选择 `--attach` 保留原件并接入。详见[接入方式](interactive-prd-init/SKILL.md#选择接入方式)。项目日志记录首轮范围，模板不会替用户确认业务规则。

维护时用[对象关系与验收](interactive-prd/README.md#按业务对象核对交付)反查页面、操作、数据流和未决问题。在项目的 `prd` 中运行 `python -I -B -X utf8 runtime/review.py --finish --gaps` 一次检查资料、离线包、阅读器和验收缺口。加 `--control save` 或 `--object record` 可限定业务验收范围，也可使用本机阅读页的「业务对象」。可按对象、控件和已归档版本导出 Markdown、JSON 或可离线筛选的 HTML。

在「导出文档」中选择 PRD 或 Spec，点「复制给 Agent」交给 Codex 生成文件，或直接下载 Markdown 或 ZIP。也可以[继续评审、整理规格或拆任务](interactive-prd/README.md#导出后交给-agent)。Matt Pocock 的 Skills 可按需选用，普通导出无需安装扩展。

## 打开项目

- 双击项目的 `prd/prd.html` 可离线查看。页面与本机草稿不需要联网。
- 要保存到项目，运行 `prd/启动交互式PRD.cmd` 或从项目的 `prd` 目录运行 `python -I -B -X utf8 runtime/harness.py`。主库在 `requirements/prd.sqlite`。使用项目独立的编号和示例数据。
- 迁移前保存并停止写入，复制整个 `prd` 目录。若外部另有设计稿、规则文件或原始需求，请单独保留。已初始化的项目不用再次初始化。
- 初始化脚本负责创建工作区。页面制作、控件绑定、画板同步和真实交互验收仍需 Agent 完成。统一检查和控件关系查询使用 Node.js 18.3+。没有 Node.js 时可用 `review.py --strict` 核对资料和证据，需注明阅读器校验未执行。

<a id="runtime"></a>

## 基座更新与回退

基座版本独立于用户创建的需求版本和资料修订号。本机服务的阅读页自动比对当前基座、已安装 Skill 和 GitHub 主分支的版本。只读取公开的 [version.json](interactive-prd/assets/version.json)，请求不包含项目内容。发现新版才提示，不自动下载代码或改写项目。

同一用户的项目共享 7 天缓存，按上次尝试时间计，失败也计入。Windows 缓存在 `%LOCALAPPDATA%/.interactive-prd-update.json`，其他环境使用已有的 `XDG_CACHE_HOME` 或用户主目录。离线时保留上次成功结果。设置 `INTERACTIVE_PRD_OFFLINE=1` 关闭远端查询。双击本地 HTML 和导出的快照不会请求更新。

在项目的 `prd` 目录运行以下命令。只有 `--refresh` 会主动跳过本周缓存。

```powershell
python -I -B -X utf8 runtime/workspace.py status
python -I -B -X utf8 runtime/workspace.py status --refresh
python -I -B -X utf8 runtime/workspace.py portable
```

`portable` 核对数据库、派生资料、已登记的历史快照、日志索引、运行文件和可静态打包的资源。动态请求、外部设计稿和实际业务行为仍需单独验证。

升级前关闭本机服务，保存并备份项目，核对当前版本和本地修改。获取新版仓库后，从**工具仓库根目录**运行下列命令。回退只在需要时执行，替换为升级时输出的可信备份路径。

```powershell
python -I -B -X utf8 interactive-prd/assets/workspace.py --root "D:/Projects/Sample/prd" upgrade
python -I -B -X utf8 interactive-prd/assets/workspace.py --root "D:/Projects/Sample/prd" rollback "D:/Projects/Sample/prd/versions/runtime-时间戳.zip"
```

旧项目缺少版本信息时状态为 `null`，首次升级前请手动核对运行文件。升级和回退会备份运行文件、重建原型包并检查项目。两者都保留项目数据库和业务原型。确认新版本体验后再处理备份。

## 验证

```powershell
python -I -B -X utf8 test_install.py
python -I -B -X utf8 test_review.py
python -I -B -X utf8 interactive-prd-init/test_handoff.py
python -I -B -X utf8 interactive-prd/assets/test_workspace.py
```

发布影响运行文件的更改时，同步更新 `interactive-prd/assets/version.json`，使用三段数字版本号。
