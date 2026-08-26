# B站关注同步工具

根据 B站公会后台实时获取的主播列表，自动同步 B站 关注，支持批量关注和取关。

## 功能

- 从 B站公会后台 API 实时获取星屿领域StarRealm旗下主播列表
- 扫码登录 B站，Cookie 本地缓存复用
- 自动对比当前关注列表，生成增减预览
- 确认后批量执行关注 / 取关
- 操作进度条实时反馈

## 使用方法

1. 安装依赖

   ```bash
   pip install -r requirements.txt
   ```

2. 运行

   ```bash
   python main.py
   ```

3. 依次扫码登录两个账号（终端显示二维码，用B站App扫描）：

   - **公会后台账号**：需具有星屿领域StarRealm 公会管理权限。扫码登录后程序自动
     预热（访问主站/直播页面种入直播后台 Cookie、提取 org_id），获取 MCN 后台完整
     权限，缓存到 `guild_cookies.json`，失效后自动重新扫码。若自动预热仍无法通过
     MCN 鉴权，则回退提示手动粘贴浏览器 Cookie。
   - **关注同步账号**：执行关注/取关操作的账号，Cookie 缓存到 `bilibili_cookies.json`，
     失效后自动重新显示二维码。

   两个账号相互独立。

## 注意事项

- 主播列表通过 `xlive/mcn-interface` 公会后台接口实时拉取，范围由公会后台账号
  隐式限定为账号所属公会（星屿领域StarRealm）。
- 每次操作间隔 2 秒，防止触发风控。
- `bilibili_cookies.json`、`guild_cookies.json`、`guild_cookie.txt` 包含登录凭证，请勿泄露。
- Cookie 过期后会自动要求重新扫码。

## 许可证

本项目基于 [AGPL-3.0](LICENSE) 协议开源。
