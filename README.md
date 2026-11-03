# B站关注同步工具

根据 B 站公会后台实时获取的主播列表，自动同步 B 站关注，支持批量关注和取关。

<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="公会名单和当前关注生成新增与取消差异，操作前先显示待确认预览。">
</p>

## 适合谁

- 负责星屿领域 StarRealm 主播关注矩阵的运营同学
- 需要“公会名单即关注名单”，并在执行前先看增减预览的人

## 能做什么

- 从 B 站公会后台 API 实时获取星屿领域 StarRealm 旗下主播列表
- 扫码登录 B 站，Cookie 本地缓存复用
- 自动对比当前关注列表，生成增减预览
- 确认后批量执行关注 / 取关
- 操作进度条实时反馈

## 使用方法

1. 安装依赖

   ```bash
   pip install -r requirements.txt
   ```

   依赖原文：`requests>=2.28`、`openpyxl>=3.0`、`qrcode>=7.0`。

2. 运行

   ```bash
   python main.py
   ```

3. 依次扫码登录两个账号（终端显示二维码，用 B 站 App 扫描）：

   - **公会后台账号**：需具有星屿领域 StarRealm 公会管理权限。扫码登录后程序自动预热（访问主站 / 直播页面种入直播后台 Cookie、提取 `org_id`），获取 MCN 后台完整权限，缓存到 `guild_cookies.json`，失效后自动重新扫码。若自动预热仍无法通过 MCN 鉴权，则回退提示手动粘贴浏览器 Cookie。
   - **关注同步账号**：执行关注 / 取关操作的账号，Cookie 缓存到 `bilibili_cookies.json`，失效后自动重新显示二维码。

   两个账号相互独立。

## 注意事项（原文保留）

- 主播列表通过 `xlive/mcn-interface` 公会后台接口实时拉取，范围由公会后台账号隐式限定为账号所属公会（星屿领域 StarRealm）。
- 每次操作间隔 2 秒，防止触发风控。
- `bilibili_cookies.json`、`guild_cookies.json`、`guild_cookie.txt` 包含登录凭证，请勿泄露。
- Cookie 过期后会自动要求重新扫码。
- `filter_config.json` / `filter_config.py` 可配置排除名单，预览中会单独列出已跳过的过滤用户。

## 限制

- 需公会后台账号具备对应公会管理权限，否则拉不到完整名单。
- B 站接口与风控策略会变，批量操作前务必核对预览中的新增与取消数量。
- 凭证文件不要提交到版本控制或外发。

## 许可证

本项目基于 [AGPL-3.0](LICENSE) 协议开源。
