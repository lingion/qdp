# qdp v114.1.0

> Reliability and safety release for the CLI, downloader, and local web player.

## What's New

### One-command self-update

`qdp update` updates in place (`--check` only checks). The updater no longer silently no-ops on macOS where `timeout` is absent.

### XDG config paths

All config paths honor `XDG_CONFIG_HOME`.

### Non-interactive setup and fresh-install reliability

Config wizard and bundle credential fetch fall back through the reverse proxy, so CN direct-connect timeouts no longer stall setup. `pip install` works again (a missing comma in setup.py made it a syntax error).

## Fixes

- Web API: domain exceptions no longer kill the connection mid-response; `/api/me` probing passes the right arguments; error strings are credential-redacted on every failure path.
- Downloads: truncated chunked responses are validated with mutagen before rename, so broken audio never lands in the library; FLAC cover embedding no longer wipes the whole tag set (`os.getsize` typo); `download-tagged` writes atomically and actually consumes its worker pool; permanently failed items are not retried forever; cached truncated responses are not replayed; skipped counters are real and survive across rounds.
- Player security: SSRF/CSRF/LAN-token hardening; image-proxy allowlist matches hostname suffixes instead of substrings.
- Stability: `HOME`/`APPDATA` unset no longer crashes at import; crash-leftover `.NN.PID.tmp` files are swept; null quality metadata no longer crashes smart_discography; album-directory parsing failures no longer crash inspect_album; HTTP 4xx is not misclassified as a network retry.
- Behavior: `check-only` truly checks without writing the download database; `embed_art` config is wired and effective; quality-fallback catches InvalidAppSecretError; playlist/label batches are no longer mis-filtered by the main-artist lock; proxy failure falls back to direct connect and `force_proxy` is honored.
- `config.ini` writes are atomic with 0600 permissions across all five write sites.
- New `QDP_WEB_OFFLINE` switch makes smoke tests run with zero upstream requests.

## Verification

- Tests: pytest 170 passed (CI on 3.10 and 3.12 green); offline smoke rc=0. All local mocks/fixtures.
- Version 114.1.0 is the single source across CLI / web / frontend.

---

# qdp v114.1.0

> CLI、下载器与本地网页播放器的可靠性与安全版本。

## 新增

### 一键自更新

`qdp update` 原地更新(`--check` 只查不更)。macOS 缺 `timeout` 命令不再静默假更新。

### XDG 配置路径

全部配置路径支持 `XDG_CONFIG_HOME`。

### 非交互配置与全新安装可靠性

配置向导与 bundle 凭据获取走反代兜底,CN 直连超时不再卡死。`pip install` 恢复可用(setup.py 漏逗号致语法错误已修)。

## 修复

- Web API:域异常不再中断连接;`/api/me` 探测参数正确;全部失败路径的异常字符串统一脱敏凭据。
- 下载:chunked 截断响应 rename 前经 mutagen 校验,坏音频不再落库;FLAC 封面嵌入不再抹掉整份标签(`os.getsize` 笔误);`download-tagged` 原子落盘且真正消费 worker 池;永久失败项不再无限重跑;缓存截断响应不再回放;skipped 统计真实且跨轮保留。
- 播放器安全:SSRF/CSRF/LAN token 加固;image-proxy 白名单改 hostname 后缀匹配,堵子串绕过。
- 稳定性:`HOME`/`APPDATA` 未设不再 import 崩溃;崩溃残留 `.NN.PID.tmp` 自动清扫;null 画质元数据不再打崩 smart_discography;专辑目录解析失败不再崩 inspect_album;HTTP 4xx 不再误判网络重试。
- 行为:`check-only` 真正只查不写下载库;`embed_art` 配置接线生效;画质降级捕获 InvalidAppSecretError;歌单/厂牌批量不再被主艺人锁定误过滤;代理全挂直连兜底且 `force_proxy` 生效。
- `config.ini` 五处写入点统一原子写(0600)。
- 新增 `QDP_WEB_OFFLINE` 开关,smoke 测试零上游请求。

## 验证

- 测试:pytest 170 通过(CI 3.10/3.12 全绿);离线 smoke rc=0。全部本地 mock/fixture。
- 版本 114.1.0 为 CLI / web / 前端单一来源。