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
rust/target/release/maple-exp.exe locate <hud-band.png>
rust/target/release/maple-exp.exe exp <onnxruntime.dll> <ch_PP-OCRv3_rec_infer.onnx> <field.png>
rust/target/release/maple-exp.exe level <onnxruntime.dll> <ch_PP-OCRv3_rec_infer.onnx> <badge.png>
Get-Content <events.jsonl> | rust/target/release/maple-exp.exe replay
rust/target/release/maple-screen.exe hud <left> <top> <width> <height>
rust/target/release/maple-screen.exe quiz <left> <top> <width> <height>
rust/target/release/maple-screen.exe watch <onnxruntime.dll> <ch_PP-OCRv3_rec_infer.onnx>
rust/target/release/maple-screen.exe record <onnxruntime.dll> <ch_PP-OCRv3_rec_infer.onnx> <history.sqlite3>
rust/target/release/maple-screen.exe desktop <onnxruntime.dll> <ch_PP-OCRv3_rec_infer.onnx>
```

`maple-screen` 在 Windows 上按《冒险岛怀旧服》窗口客户区物理像素取样，检查窗口身份、最小化、位置、DPI、边界及采样点遮挡。HUD 入口用原数字模板；答题入口采用 Windows 简体中文 OCR，保留换行并走近似候选路径。该引擎不能提供原 RapidOCR 的字符置信度。窗口与采集回调的综合行为仍需真实游戏验收。

`desktop` 打开 Win32 原生统计面板，显示识别状态、当前经验、累计收益及分均，支持暂停和继续。可选最后一个数据库路径开启记录。将 DLL 与模型按上述原名放在可执行文件旁，双击 `maple-screen.exe` 即可打开观察模式。面板不置顶，当前未部署为原软件的桌面快捷方式。

`replay` 从标准输入逐行接收 JSON，在同一会话中输出状态、分均及收益。所有 at 字段用单调秒数。下面的两帧依次输出 baseline 和 20 点收益。

`watch` 自动在游戏底部定位经验栏和等级牌，输出实时经验、等级、收益及五档分均。`record` 在同一路径上增加单实例互斥、事务写入和 v1 接续，数据库路径由调用者指定。两个命令都接受可选的最后一个参数限制采样次数。经验与等级识别加载本地 ONNX Runtime DLL 与原 PP‑OCRv3 行识别模型。安装原版依赖的电脑可在 `Lib/site-packages/onnxruntime/capi/` 和 `Lib/site-packages/rapidocr_onnxruntime/models/` 找到这两个文件。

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
| 采样与计账 | 自动经验锚点、HUD 数字、同帧多路 ONNX 经验和等级识别、自动升级、实时观察、事务记录、窗口速率 | 真实游戏长时间对照，全部暂停／人工重建基线入口、检测诊断及时间接续边界 |
| 战斗与花 | 轨迹记账、补花预测、提醒档位 | 实时检测到轨迹的衔接、花图识别与计时证据、原声播放与防重叠 |
| 历史 | 只读日汇总、写入样本／北京时间分摊／v1 检查点的原子事务、校验并恢复已提交经验和窗口、首帧零增量 | 无 v1 快照的旧版本写入迁移、完整导出和回看 |
| 桌面与网页 | 原生统计面板与暂停／继续、原生答题选区、题库、地图最短路、命令所有权原语 | 原悬浮球、完整面板、窗口会话、动画、HTTP 全协议与界面交互、地图交互 |
| 启动与发行 | Cargo 独立 EXE、与原版共享的写入者互斥、可重跑安全检查 | 评审派发与租约持久化、原桌面快捷方式与安装包全流程 |

277 张去重经验裁图与 Python 逐字段对照一致，其中接受 263 张、拒绝 14 张。两张 HUD 条带定位一致。13 张历史输入的原始行识别文本与置信分数一致，7 张等级裁图的决策一致。Windows 测试用可见窗口完成截取、自动定位、识别、落库、重新启动；Python 原版随后恢复同一个会话和全部 3 条记录。SQLite 另测了跨天分摊、第二写入者和事务中途失败回滚。

[状态机清单及验证边界](../formal/README.md) · [安全审查](../formal/security.md)
