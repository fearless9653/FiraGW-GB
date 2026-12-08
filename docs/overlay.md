# 融合规则

规则写在仓库根目录的 [config.yaml](../config.yaml)。本地字体目录通过命令行参数传入，不写入配置文件。

- 只输出 Light / Regular / Medium 三个静态比例宽字重。
- 只替换 cmap 交集（含西文标点与交集内的 PUA）；不补覆盖字体独有码位，不拷贝其独有私用区字形。
- Fira Sans 的轮廓和水平度量按 unitsPerEm 缩放到底本 UPM 后写入；保留文楷的行高、垂直度量和 UVS。
- 不替换汉字、谚文、中文全角标点（它们通常不在交集内）。
- 新字形名称默认前缀为 `fg.`。
- 不迁移斜体、可变轴、旧版 `kern` 表与 hinting。

## OpenType 特性

由 `config.yaml` 的 `features` 段控制，在文楷原有 GSUB/GPOS 上**追加** Fira 的选定查找，不整表替换：

- `import: [liga, kern]`：迁入后由 shaping 默认启用——标准连字与西文字距。
- `optional: [tnum, case, zero]`：可开关。`zero` 把普通 `0` 换成 Fira 的 `zero.zero` 斜杠零；**不会**把斜杠零烘焙进默认 U+0030。`tnum` 与 `zero` 同时开启时，先换成等宽 `zero.tf`，再换成斜杠等宽零 `zero.tf.zero`。
- 不支持 `bake_zero`：配置中若写 `bake_zero: true` 会直接报错。
- 明确不迁：`onum` / `lnum` / `pnum`、`smcp` / `c2sc`、`cpsp`、Fira `calt`、`ordn`、`locl`、风格集 `ss*`、`salt` / `aalt`，以及 `frac` / 上下标等。

特性所需的未编码备用字形（如 `fi`、`*.tf`、`*.case`、`zero.zero`）会额外拷贝并加 `fg.` 前缀；文楷面向 CJK 的特性予以保留。

家族名、字重、上游仓库、资产匹配、缩放、保留名校验、版权与版本拼接都在配置里。菜单家族名为 `FiraGW GB`（取自 Fira + LXGW），PostScript 与输出文件名使用无空格的 `FiraGWGB`。

## 版本号

对外版本号拼接底本稳定 GitHub Release 与覆盖端固定版本，用横杠连接，并去掉 tag 上的 `v` 前缀。例如底本 `v1.530`、覆盖 `4.301`，得到 `1.530-4.301`。name 表 nameID 5 写为 `Version 1.530-4.301`，GitHub Release 的 tag 也用这个字符串。

`head.fontRevision` 只能存放 16.16 定点数，无法写入带横杠的版本，默认取底本版本（如 1.530）。完整拼接版本以 name 表为准。

底本只跟随稳定 Release：排除 draft、prerelease，以及 tag 中带 rc、pre、alpha、beta、nightly、snapshot 的版本。覆盖端 Fira Sans 已停止迭代且无 Release，配置为 pin 到 `4.301` 与固定 commit，不跟踪源码 HEAD。
