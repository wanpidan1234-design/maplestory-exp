# Rust 原生迁移

基线是 `main@f28b16c`。本目录生成两个独立的本机程序。均可单独运行，生产路径无需 Python。SQLite 只读历史命令支持旧库。原桌面、浏览器及打包入口仍在仓库根目录。

## 构建及运行

```powershell
cargo build --release --locked --manifest-path rust/Cargo.toml
rust/target/release/maple-exp.exe history <history.sqlite3>
Get-Content <events.jsonl> | rust/target/release/maple-exp.exe replay --resume <history.sqlite3>
rust/target/release/maple-exp.exe route map-atlas/data 0 10000
rust/target/release/maple-exp.exe quiz "在魔法密林见不到的 NPC 是谁？"
rust/target/release/maple-exp.exe hud <cropped-number.png>
Get-Content <events.jsonl> | rust/target/release/maple-exp.exe replay
rust/target/release/maple-screen.exe hud <left> <top> <width> <height>
rust/target/release/maple-screen.exe quiz <left> <top> <width> <height>
```

`maple-screen` 在 Windows 上按《冒险岛怀旧服》窗口客户区物理像素取样，检查窗口身份、最小化、位置、DPI、边界及采样点遮挡。HUD 入口用原数字模板；答题入口采用 Windows 简体中文 OCR，保留换行并走近似候选路径。该引擎不能提供原 RapidOCR 的字符置信度。窗口与采集回调的综合行为仍需真实游戏验收。

`replay` 从标准输入逐行接收 JSON，在同一会话中输出状态、分均及收益。所有 at 字段用单调秒数。下面的两帧依次输出 baseline 和 20 点收益。

```jsonl
{"op":"sample","at":1,"value":100,"cap":200}
{"op":"sample","at":2,"value":120,"cap":200}
```

| 命令 | 输入与语义 |
|---|---|
| sample、rebase、confirm | at、value、可选 cap。绝对经验记账、跳过差值或确认升级。 |
| frame | 另带可选 level、percent。按连续票数、持续时间、百分比和旧上限处理自动升级。 |
| pause、start、freeze、reset | 暂停、继续、丢失可见性、重建会话。恢复首帧零增量。 |
| end、poll、clear_forecast | end 接收 at、可选 estimated。poll 接收 at、allowed、music，输出档位及应否发声。 |
| combat | at、可选 vitals、damage 数组。输出 HP/MP 及飘字去重事件。 |
| monsters | at、bars、moving、scale。输出跟踪编号、击杀和后续改名。 |

## 验证

```powershell
cargo test --locked --manifest-path rust/Cargo.toml
cargo clippy --locked --manifest-path rust/Cargo.toml --all-targets -- -D warnings
cargo audit --file rust/Cargo.lock
python formal/parity.py rust/target/release/maple-exp.exe
python formal/windows_capture_check.py rust/target/release/maple-screen.exe
```

差分脚本使用安装原应用依赖的 Python。覆盖 196 帧经验／自动升级和五个分均窗口、250 个预测事件、42 个题库输入、21 个 HUD 模板、80 帧战斗／击杀、旧库跨北京时间午夜的只读查询和地图路线。屏幕验证使用临时可见的原生窗口，实测 GDI 到数字模板的链路。项目使用的 Rust 工具链为 1.100.1，Windows MSVC x86_64。

## 整机替换尚缺的部分

| 子系统 | 当前 Rust 能力 | 替换验收还需完成 |
|---|---|---|
| 采样与计账 | 可见选区采样、HUD 数字、可信经验帧回放、自动升级、窗口速率 | 自动经验锚点、多路 ONNX OCR、时间及恢复快照、持续运行与实际游戏对照 |
| 战斗与花 | 轨迹记账、补花预测、提醒档位 | 实时检测到轨迹的衔接、花图识别与计时证据、原声播放与防重叠 |
| 历史 | 只读日汇总、校验旧版 v1 检查点与数据库锚点、恢复已提交经验和窗口、首帧零增量 | 写入事务、无 v1 快照的旧版本迁移、完整导出和回看 |
| 桌面与网页 | 原生答题选区、题库、地图最短路；命令所有权原语 | 原悬浮球、面板、窗口会话、动画、HTTP 全协议与界面交互、地图交互 |
| 启动与发行 | Cargo 独立 EXE、可重跑安全检查 | 单实例、评审派发与租约持久化、原桌面快捷方式与安装包全流程 |

[状态机清单及验证边界](../formal/README.md) · [安全审查](../formal/security.md)
