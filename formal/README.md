# 状态机核查与 Rust 迁移

核查基线为 `main@f28b16cfc34aaed6dbf3e3af6d659f1264c9370e`。仓库含桌面统计、Windows 捕获、网页桥、答题、地图和启动评审。当前 Rust 交付的可用入口见 [Rust 使用说明](../rust/README.md)。

## 源码覆盖

`inventory.py` 从指定提交的 Git 对象读取源码。72 个产品及工具文件产生 8,936 个语法位置，57 个测试文件产生 3,105 个位置，另有 4 个地图数据脚本。索引记录文件、行号、作用域、所在 if 分支和读出的赋值、调用、返回或异常。它包含普通局部变量。提前退出、循环、线程交接、数据库约束和跨函数调用需要结合控制流和业务规则解释。

`control_flow.py` 对 62 个 Python 模块提取 CPython 3.13 基本块、跳转和异常表，对 4 个 JavaScript 程序提取 ESLint 代码路径。每个函数、回调、模块顶层各有入口。生成的 BaselineFlow 用程序计数器遍历 1,342 个入口、15,417 个块和 21,991 条边。TLC 生成 38,750 个状态，15,417 个不同状态全部出队，检查了索引范围和函数内边界。源映射的第 1 项对应 pc=1。异常边采取保守近似，调用作为一个块内操作，所有入口都可能启动。该图没有模拟真实的输入值、调用栈、静态网页事件或线程调度。三个 HTML 与三个 CMD 入口另在语法清单中。

## 从命令到状态

生成结果直接保存在 [BaselineFlow.tla](generated/BaselineFlow.tla)、[TLC 配置](generated/BaselineFlow.cfg) 和 [程序计数器到源码的映射](generated/source-map.json)。

| 子系统与源码入口 | 事件、守卫及状态变化 | 验证范围 |
|---|---|---|
| 采样调度 · app.py、orb.py、game_capture.py、fast_capture.py | 启动→定位／框选→记录。采样带代次；暂停、重新选区、游戏移动／最小化、旧结果返回、恢复和退出分别更新代次或可信状态。历史写入失败会阻止继续记录。 | Recorder 对代次和提交边界建模；实际窗口归属、DPI、驱动及计时依赖运行环境。 |
| 经验账本 · tracker.py、auto_level.py | 首帧建基线、正常／零收益、旧时间戳、经验下降、等待等级投票、已阻断、确认升级／跳过差值、暂停与阻断并存、恢复首帧。未知旧上限只记新等级已见部分。 | Ledger 使用 0–3 经验和固定旧上限 4。自动等级和真实数值用独立实现差分。 |
| 分均与趋势 · tracker.py、minute_chart.py、ui_charts.py、multiscale_view.py | 可信读数推动观察时钟；未预热／预热／就绪、失效、过时、断档接续和未知旧尾。暂停或重启后重新锚定。 | Rust 差分比较五个窗口的观测时长、速率和缺口。连续浮点时间未穷举。 |
| 识别 · experience_ocr.py、level_ocr.py、hud_digits.py、damage_digits.py、image_assets.py | 模板定位→裁剪→多路候选→置信／字符／几何过滤→接受或拒绝；缓存命中和旧画面过期改变后续路径。 | Rust 已移植 HUD 数字模板、经验／等级 ONNX 及锚点，经验 277 图含 14 个拒绝结果与 Python 一致；真实游戏长时验收待完成。 |
| Buff 与声音 · flower_buff.py、flower_service.py、flower_cadence.py | 新图案、候选秒数、确认／估计计时、遮挡、疑似补花、确认无花、固定预测、到期、续花清除。静音、试听、防重叠和持久化是独立状态。 | Forecast 对固定结束锚点、跳过档位、取消和重复播放建模，九个时间区间代表值；像素消歧、声卡和真实声音不在该模型内。 |
| 历史 · history_store.py、history_calendar.py、history_reader.py、app_time.py、history_view.py | 建立／接续会话→提交明细／按日投影／接续快照→结束或显式清除。保存失败回滚；老库迁移、缓存增量更新、跨北京时间午夜、CSV 导出各有独立分支。 | Recorder 将同一 SQLite 事务抽象为一次提交。Rust 与 Python 双向恢复 v1 检查点，已验证跨天汇总、事务中途失败和过期写入者。 |
| 战斗 · combat_service.py、combat_tracker.py、combat_vision.py、monster_counter.py、monster_portraits.py、combat_view.py、ui_damage.py | HP／MP 两帧确认、变化与上限切换；飘字轨迹按位置／时间投票、去重、过期；怪物有血→空血持续→一次击杀→未知名称补记；移动断开连续性。 | Kill 使用单轨迹、饱和计数 2、间隔已达／未达及改名，忽略目标关联几何误差。 |
| 答题 · quiz_helper.py、quiz_capture.py、quiz_bank.py、quiz_release_entry.py | 选区可用→运行／忙→提交识别；停止／重选改变代次，过时任务丢弃；匹配、近似多候选、无匹配及选项不可见。 | Quiz 把活动代次相等性化为 current/old，单个在途任务。题库与 Rust 另作差分。 |
| 网页 · web_start.py、web_bridge.py、web/app.js、web/index.html | 配对／断开／换码，来源与 Host、Bearer 检查；入队、满、超时、取消、UI 获权、完成；截图票据绑定游戏几何与时效；前端代次避免旧响应覆盖。 | Access 检查抽象路由、来源、主机及凭证组合；CommandExpiry 检查过期与取消交错。实际 HTTP 由现有回归覆盖。 |
| 窗口 · orb.py、ui_midnight.py、ui_orbit.py、ui_session.py、web_restore_ui.py、ui_theme.py | 隐藏／展开／收起、拖动、简化／完整、最小化、透明度与声音开关；窗口集合与位置独立保存，关闭面板仍保留坐标。 | 控制流索引与原回归；Rust 原生界面尚未对齐。 |
| 动画和反馈 · ui_feedback.py、ui_levelup.py、ui_levelup_frames.py | 首次观察记录基线；新事件开始脉冲、帧播放、排队／合并、结束、清理回调。 | 控制流索引；定时与视觉结果待对齐。 |
| 启动评审 · startup_review*.py、ui_review.py | 可信首帧触发、维护抑制、去重入队、领取／忙、续租、过期、释放、耗尽、完成、回执与恢复。 | ReviewQueue 含两个任务、两个领取者、三次尝试，以领取序号抽象租约令牌；续租和实际进程以外部条件表示。 |
| 诊断 · analysis_log.py、recognition_diagnostics.py、verify_live.py | 事件限频、异步写入、队列拥塞、结束排空；实屏探针采集并汇总。 | 源码索引以基线实际跟踪文件为准；本机私有证据单独保留。 |
| 地图 · map-atlas/atlas.js、navigation-core.js、roar-core.js、各 Python 采集和构建工具 | 地图／区域／地图层切换、搜索、路线起终点、有向可达性、视口缩放、狮吼范围叠加；资源命中、下载重试、停止、校验、打包。 | JS 代码路径索引，Rust 最短路核对。浏览器交互和采集工具未完成 Rust 迁移。 |
| 发行与启动 · start*.cmd、release_*.py、build_release.py | 参数选择、单实例检测、依赖／素材发现、打包、原生依赖选择、冻结自检和退出状态。 | 入口清单；Rust 的 Cargo release 构建独立验证。 |

## 有界验证

TLC 2.19，Java 17，广度优先。每行是独立模型的可达状态数。模型刻意拆开以保留可审阅的边界，各行相加不能得出整个产品的状态数。

| 模型 | 不同状态 | 检查项 |
|---|---:|---|
| Ledger | 48 | 恢复首帧收益为零，正收益须来自记账或有效确认 |
| Forecast | 202 | 固定目标不后移，每轮已播放次数受已消费档位约束，静音时播放数不增长 |
| ReviewQueue | 220 | 单消费者、有限重试、终态稳定 |
| Quiz | 7 | 停止后清空，旧代次不能首次显示答案 |
| Recorder | 39 | 旧回调不能提交，已提交序号一致，恢复首帧不计离线收益 |
| Kill | 20 | 两次存活及归零证据，单轨迹一次击杀，改名不增加数量 |
| Access | 60 | 私有读取和入队必须通过配对检查；公开和预检入口无私有副作用 |
| CommandExpiry | 4 | 原子领取后的超时处理继续调度 |
| CommandExpiryBaseline | 7（提前停止） | 基线抽象发现 PumpAlive 反例；检查器以预期失败退出 |

账本另做了规约到可执行程序的对照。`ledger_edges.py` 读取 TLC 输出的有标签图，从初态重建到每条边的最短前缀，把全部 242 条有标签跳转送入 Rust 命令行。1,095 条输入（含重置和前缀）逐步核对运行模式、该步收益和累计值。隐藏冻结与未建基线在规约上合并，真实时间与经验值仍受上述边界限制。

这些是安全性质。没有对永久遮挡、操作系统公平调度、磁盘一定可写、外部 OCR 一定返回、UI 最终一定响应作活性保证。

## 复查命令

在仓库根目录使用 Python 3.13。语法索引依赖 `tree-sitter` 和 `tree-sitter-javascript`。生成控制流时另需 Node.js 与 ESLint 9.39.1。TLC 使用 TLA+ Tools v1.7.4 中的 JAR，SHA-256 为 `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`。

```powershell
python formal/inventory.py f28b16c state-sites.json
python formal/control_flow.py f28b16c flow <eslint-package-directory>
python formal/check.py <tla2tools.jar>
python formal/ledger_edges.py <tla2tools.jar> rust/target/release/maple-exp.exe
# 在生成目录 flow 中运行
java -XX:+UseParallelGC -cp <tla2tools.jar> tlc2.TLC -workers 2 BaselineFlow
```

[TLA+ 工具说明](https://lamport.azurewebsites.net/tla/tools.html) · [安全审查](security.md)
