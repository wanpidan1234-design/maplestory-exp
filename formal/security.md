# 安全核查

基线 `f28b16c`。Bandit 1.9.4 对 62 个生产及工具 Python 文件、13,231 行源码做 AST 扫描，解析错误 0。高严重性 0，中 8，低 67。数量按规则命中计算。另审查了浏览器存储、DOM 输出、配对、SQL 参数和回调所有权。未运行任何主动网络攻击。DeepSec 面向密码协议的轨迹等价；该项目的实际检查采用源码扫描、依赖公告匹配和 TLC。

| 编号 | 影响与证据 | 处置 |
|---|---|---|
| S1 · 可用性 | `web_bridge.py:107` 原逻辑在判定过期后分两步检查 Future 并写异常，等待线程可以同时取消；异常会使本轮函数提前退出，命令泵失去后续调度。TLC 在四个状态长的交错中发现此问题。 | 新分支先以 Future 的原子接口取得所有权，随后判断过期。Rust 命令状态机采用原子比较交换。Python 桥回归与 TLA 修订模型分别检查实现和设计。 |
| S2 · 离线采集边界 | `map-atlas/collect_maps.py:58` 从 URL 读取完整响应，部分 URL 来自上游页面配置（第 140 行）。上游内容或重定向变化能改变目的地，响应大小影响采集进程内存。 | 限制下载目标与每跳重定向的 HTTPS 主机，限制单个资源大小。影响地图构建工具，此项尚未修复。 |
| S3 · 本机启动边界 | `web_start.py:26` 校验回执中的本机主机与端口，随后浏览器打开第 34 行的回执 URL。托管 URL 没有相同的目标约束。本项依赖本机回执可被更改。 | 从固定本机或 Pages 地址和已验证的配对信息重新构造浏览器目标。尚未修复。 |
| S4 · 浏览器配对凭证 | `web/app.js:19` 和第 25 行将 Bearer 保存在 sessionStorage，该页及同源可执行脚本可读取。第 187 行断开会清理；`web/index.html:6` 配置 CSP，服务每次启动换码。 | 缩短驻留时间，或使用独立受信来源。未观察到凭证泄露或确认的脚本注入。 |
| S5 · Python 依赖 | 对本机项目虚拟环境 22 个确切安装版本运行 pip-audit。Pillow 12.3.0 命中 42 个不同公告 ID，pip 25.1.1 命中 6 个，setuptools 84.0.0 命中 1 个。工具原始输出 55 行，pip 有重复记录。运行包与构建工具的可达性不同。 | 原始结果中的修复版本分别含 Pillow 13.0.0、pip 26.2 或以上、setuptools 84.1.0。现有虚拟环境和已安装 EXE 未在这次检查中升级。 |
| S6 · Rust 依赖 | cargo-audit 在迁移初版识别 `RUSTSEC-2026-0459`，涉及打包的 libsqlite3-sys 0.35.0。 | 新分支更新至 rusqlite 0.43.0 与 libsqlite3-sys 0.40.0，锁文件复扫通过。 |

Bandit 的 5 个 B608 中等级提示分别位于 combat_service.py:89、combat_view.py:174、history_reader.py:36、history_store.py:270、web_bridge.py:395。复核所见动态片段为代码选择的列、排序或 SQL 子句，用户值经占位符绑定，未确认 SQL 注入。3 个 B310 位于 web_start.py:30、map-atlas/build_navigation.py:45、map-atlas/collect_maps.py:58；其中本机探测目标为代码固定的 loopback 地址。67 个低等级命中包括 assert、子进程接口和异常处理。当前结论仅覆盖上述人工复核和工具规则。

[Bandit](https://bandit.readthedocs.io/en/latest/) · [DeepSec](https://deepsec-prover.github.io/) · [RustSec](https://rustsec.org/)
