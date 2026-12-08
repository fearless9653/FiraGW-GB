# 本地运行与工作流

## 依赖

- Python 3.12+
- fonttools、PyYAML，见仓库根目录的 [requirements.txt](../requirements.txt)

```bash
python -m pip install -r requirements.txt
```

## 本地构建

准备上游 TTF，通过参数传入目录。源字体与融合成品不纳入版本库。输出默认写入已被忽略的 `build/out/`。在仓库根目录执行：

```bash
python -m firagw build --config config.yaml \
  --base-dir <文楷 TTF 目录> \
  --overlay-dir <FiraSans Normal/Roman 目录> \
  --base-version 1.530 \
  --overlay-version 4.301 \
  --out-dir build/out
```

也可分步执行 `overlay` 与 `verify`。从其他目录启动时，可使用 `python scripts/firagw.py build ...`。默认读取仓库根目录的 `config.yaml`。

使用本地目录时必须同时给出 `--base-version` 与 `--overlay-version`。不指定本地目录时，会按配置下载文楷最新稳定 Release，并从固定 pin 的 Fira Sans 仓库归档解出覆盖字体，缓存到 `build/cache/`。

`python -m firagw version` 只查询文楷 Release 元数据，覆盖端直接使用 pin 的 `4.301`（或直接使用 `--base-version` 与 `--overlay-version`），打印去掉 `v` 前缀后按配置规则拼接的版本号，不下载字体。可加 `--base-tag` 指定文楷；`--overlay-tag` 在已配置 pin 时会被忽略。

默认文件名：

- 底本：`LXGWWenKaiGB-{Light,Regular,Medium}.ttf`（不要用 Mono）
- 覆盖：`FiraSans-{Light,Regular,Medium}.ttf`（Normal/Roman；不要用 Italic / Compressed / Condensed / Mono）
- 输出：`FiraGWGB-{Light,Regular,Medium}.ttf`

成功后，`build/out/` 中会生成三个 TTF、`OFL.txt`、`intersection-*.txt` 和 `RELEASE_NOTES.md`。校验失败返回非零退出码，不会写出发布清单，不得发布。

## 工作流

[`.github/workflows/release.yml`](../.github/workflows/release.yml) 每天 01:27 UTC（09:27 Asia/Shanghai）运行，也可用 `workflow_dispatch` 手动指定 `base_tag`，或留空以使用文楷最新稳定版。覆盖端始终使用配置中的 Fira Sans pin。定时任务只在默认分支上运行。公开仓库若连续 60 天没有仓库活动，定时任务可能被静默禁用（手动触发一般仍可用，需重新启用定时工作流）。

工作流先运行 `python -m firagw version`，取得文楷稳定版本与固定的 `4.301`，去掉 `v` 前缀后拼成对外版本号（如 `1.530-4.301`），再用 `gh release view` 查询本仓库是否已有同名 Release。若已存在，则跳过下载、融合、校验和发布，并以成功结束。查询失败（鉴权、网络或限流等）时工作流失败，不会当成「没有这个版本」。若不存在，再下载上游资产并融合、校验；校验通过后发布。发布前会再查一次，避免与并发运行冲突。下载失败、资产结构与配置不符或校验失败时失败退出，不会发布。

附件为三个 TTF、`OFL.txt` 和各字重交集清单。说明中写明上游版本、来源链接，并标明这是非官方衍生字体。权限仅 `contents: write`。

文楷使用 `LXGWWenKaiGB-{Light,Regular,Medium}.ttf`（排除 Mono）；Fira Sans 从仓库归档 `Fira_Sans_4_3/Fonts/Fira_Sans_TTF_4301/Normal/Roman/FiraSans-{weight}.ttf` 解出。上游若改打包方式，应更新 `config.yaml` 中的 `release.assets` 或 `pin`。

## 仓库不含字体文件

源字体与成品已由 `.gitignore` 排除，可从 GitHub Release 获取，或按上文本地生成。
