import json
import os
import time
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import qrcode
import requests


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FOLLOW_COOKIE_FILE = os.path.join(SCRIPT_DIR, "bilibili_cookies.json")
GUILD_COOKIE_FILE = os.path.join(SCRIPT_DIR, "guild_cookies.json")
GUILD_COOKIE_STR_FILE = os.path.join(SCRIPT_DIR, "guild_cookie.txt")

SESSION = requests.Session()
GUILD_SESSION = requests.Session()
GUILD_COOKIE_STR = None  # 公会后台完整 Cookie 字符串（warm-up 后序列化）

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
}

MY_UID = None
BILI_JCT = None
REQUEST_INTERVAL = 2

NAV_URL = "https://api.bilibili.com/x/web-interface/nav"
QR_GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
GUILD_USERINFO_URL = "https://api.live.bilibili.com/xlive/mcn-interface/v1/permissions/GetUserInfo"
SPI_URL = "https://api.bilibili.com/x/frontend/finger/spi"

# QR 登录后 warm-up 访问的 URL，触发 B站种下直播后台所需 cookie（LIVE_BUVID 等）
WARMUP_URLS = [
    "https://www.bilibili.com/",
    "https://api.bilibili.com/x/web-interface/nav",
    SPI_URL,
    "https://live.bilibili.com/",
    "https://api.live.bilibili.com/xlive/web-room/v1/index/getInfoByRoom?room_id=1",
]

QR_POLL_INTERVAL = 2
QR_TIMEOUT = 180

# 扫码状态码
QR_WAITING = 86101      # 未扫码
QR_SCANNED = 86090      # 已扫码，等待确认
QR_EXPIRED = 86038      # 二维码已过期


def login():
    """登录关注同步账号（终端扫码），Cookie 缓存到本地，失效时自动重新扫码。"""
    global MY_UID, BILI_JCT
    _ensure_login(SESSION, FOLLOW_COOKIE_FILE, "关注同步")
    for c in SESSION.cookies:
        if c.name == "bili_jct":
            BILI_JCT = c.value
        elif c.name == "DedeUserID":
            MY_UID = c.value


def get_guild_streamers_login():
    """登录公会后台账号（终端扫码），并 warm-up 获取 MCN 后台完整权限 Cookie。

    QR 登录后执行 warm-up：访问主站/直播页面触发 B站种下 LIVE_BUVID 等浏览器
    cookie，从 finger/spi 获取 buvid3/buvid4，再调用 GetUserInfo 取出 org_id
    写入 cookie，最后补全缺失的设备指纹 cookie。处理后的完整 Cookie 缓存到
    guild_cookies.json（session 级）和 guild_cookie.txt（字符串级），失效时
    自动重新扫码。若 QR warm-up 仍无法通过 MCN 鉴权，则回退到手动粘贴 Cookie。
    参考 bilibili-manager-server 的登录链路实现。
    """
    global GUILD_COOKIE_STR

    # 优先用缓存的 session cookie（含 warm-up 后的完整 cookie 集）
    # 缓存路径：无预热结果可复用，仍需单独调一次 _validate_guild_session 验证鉴权
    if _load_cookies(GUILD_SESSION, GUILD_COOKIE_FILE):
        if _validate_guild_session():
            return
        print("公会后台缓存Cookie已过期，需要重新登录")

    # 终端 QR 扫码登录公会账号
    _qr_login(GUILD_SESSION, GUILD_COOKIE_FILE, "公会后台")
    # warm-up：补全直播后台所需 cookie + 提取 org_id
    # 预热会调一次 GetUserInfo，将其解析结果传给 _validate_guild_session 复用，
    # 避免全新登录链路中对同一端点的第二次冗余请求。
    warmup_ok, warmup_uname = _warmup_guild_session()
    # 校验 warm-up 后的 cookie 能否通过 MCN 鉴权（复用预热阶段的 GetUserInfo 结果）
    if not _validate_guild_session(cached_ok=warmup_ok, cached_uname=warmup_uname):
        print("QR 登录 + warm-up 后仍无法访问 MCN 公会后台")
        print("回退到手动粘贴浏览器 Cookie 模式")
        _prompt_guild_cookie()
    # 序列化最终 cookie 字符串供 get_guild_streamers 使用
    GUILD_COOKIE_STR = _serialize_session_cookies(GUILD_SESSION)
    _save_guild_cookie_str(GUILD_COOKIE_STR)


def _warmup_guild_session():
    """QR 登录后访问一系列页面，补全直播后台所需的 cookie。

    - LIVE_BUVID / b_nut 等：访问 live.bilibili.com 由 Set-Cookie 种入
    - buvid3 / buvid4：从 finger/spi 接口取出并写入 session
    - org_id：从 GetUserInfo 响应的 guild_id/org_id 取出并写入 session
    - 缺失的设备指纹 cookie：本地合成随机值兜底
    参考 bilibili-manager-server 的 warmUpBiliCookieJar / addDerivedUserCookies /
    addFallbackBrowserCookies。

    5 个预热 URL 之间无依赖关系，使用 ThreadPoolExecutor 并发请求以缩短最坏耗时
    （串行最坏 5*15s=75s，并发后约为单次超时 15s）。spi 的 buvid3/buvid4 解析
    结果在并发完成后统一写入 session cookies。GetUserInfo 调用在预热并发完成
    之后单独发起。

    返回 (ok, uname)：ok 表示 GetUserInfo 是否返回 code 0（即鉴权通过），
    uname 为对应账号名。供 _validate_guild_session 复用，避免重复请求同一端点。
    """
    print("正在预热公会后台 Cookie...")
    ua = HEADERS["User-Agent"]

    # 并发请求 5 个预热 URL（spi/nav 结果待并发完成后再写 cookies）
    # 预热阶段使用独立 requests.get 而非共享 GUILD_SESSION，避免多线程并发
    # 触发 requests.Session 的 cookie 写入竞态；预热的目的是触发 B站 Set-Cookie
    # 种下 LIVE_BUVID 等，但这些 cookie 后续由 org_id/spi 手动写入 + 本地兜底补全，
    # 预热 GET 的 Set-Cookie 响应头不被回写 session，仅取 spi 的 buvid 值。
    # 取当前 session 的 Cookie 头供预热请求复用登录态。
    cookie_header = "; ".join(f"{c.name}={c.value}" for c in GUILD_SESSION.cookies)
    warmup_headers = {"User-Agent": ua}
    if cookie_header:
        warmup_headers["Cookie"] = cookie_header

    spi_buvids = {}  # {'buvid3': ..., 'buvid4': ...}
    with ThreadPoolExecutor(max_workers=len(WARMUP_URLS)) as executor:
        futures = {
            executor.submit(_fetch_warmup_url, url, warmup_headers): url
            for url in WARMUP_URLS
        }
        for future in as_completed(futures):
            url = futures[future]
            try:
                resp = future.result()
            except Exception:
                # warm-up 某个 URL 失败不致命，继续处理其余结果
                continue
            # finger/spi 返回 buvid3/buvid4，暂存待并发完成后统一写入
            if SPI_URL in url and resp.headers.get("content-type", "").startswith("application/json"):
                try:
                    data = resp.json()
                except ValueError:
                    continue
                if data.get("code") == 0:
                    b3 = data["data"].get("b_3")
                    b4 = data["data"].get("b_4")
                    if b3:
                        spi_buvids["buvid3"] = b3
                    if b4:
                        spi_buvids["buvid4"] = b4

    # 并发完成后统一写入 spi 的 buvid3/buvid4（单线程写，无竞态）
    for name, value in spi_buvids.items():
        GUILD_SESSION.cookies.set(name, value, domain=".bilibili.com")

    # 从 GetUserInfo 提取 org_id 写入 session（并发预热完成后单独发起）
    ok = False
    uname = ""
    try:
        resp = GUILD_SESSION.get(
            GUILD_USERINFO_URL,
            headers={"User-Agent": ua, "Referer": "https://live.bilibili.com/"},
            timeout=15,
        )
        data = resp.json()
        if data.get("code") == 0:
            ok = True
            d = data.get("data") or {}
            uname = d.get("uname", "") or ""
            guild_id = d.get("guild_id") or d.get("org_id") or d.get("guildId") or d.get("guildID")
            if guild_id:
                GUILD_SESSION.cookies.set("org_id", str(guild_id), domain=".bilibili.com")
    except (requests.RequestException, ValueError):
        pass

    # 合成缺失的设备指纹 cookie（参考 bilibili-manager-server addFallbackBrowserCookies）
    now = int(time.time())
    existing = {c.name for c in GUILD_SESSION.cookies}
    if "b_nut" not in existing:
        GUILD_SESSION.cookies.set("b_nut", str(now), domain=".bilibili.com")
    if "buvid_fp" not in existing:
        GUILD_SESSION.cookies.set("buvid_fp", _random_hex(32), domain=".bilibili.com")
    if "LIVE_BUVID" not in existing:
        GUILD_SESSION.cookies.set("LIVE_BUVID", f"AUTO{_random_digits(18)}", domain=".bilibili.com")
    if "_uuid" not in existing:
        GUILD_SESSION.cookies.set("_uuid", str(_uuid.uuid4()).upper(), domain=".bilibili.com")
    if "b_lsid" not in existing:
        GUILD_SESSION.cookies.set(
            "b_lsid", f"{_random_hex(8).upper()}_{format(now, 'X')}", domain=".bilibili.com"
        )

    # 缓存 warm-up 后的 session cookie
    _save_cookies(GUILD_SESSION, GUILD_COOKIE_FILE)
    return ok, uname


def _validate_guild_session(cached_ok=None, cached_uname=""):
    """校验 GUILD_SESSION 能否通过 MCN 后台鉴权（GetUserInfo 返回 code 0）。

    若调用方提供了预热阶段已获取的 GetUserInfo 结果（cached_ok），则直接复用，
    不再重复请求同一端点；仅在无缓存结果时才发起一次 GetUserInfo 请求。
    """
    if cached_ok:
        if cached_uname:
            print(f"公会后台账号验证成功: {cached_uname}")
        else:
            print("公会后台账号验证成功")
        return True
    try:
        resp = GUILD_SESSION.get(
            GUILD_USERINFO_URL,
            headers={"User-Agent": HEADERS["User-Agent"], "Referer": "https://live.bilibili.com/"},
            timeout=15,
        )
        data = resp.json()
        if data.get("code") == 0:
            uname = (data.get("data") or {}).get("uname", "")
            print(f"公会后台账号验证成功: {uname}")
            return True
        return False
    except (requests.RequestException, ValueError):
        return False


def _fetch_warmup_url(url, headers):
    """请求单个预热 URL 并返回 response 对象，供 ThreadPoolExecutor 并发调用。

    使用独立 requests.get（不共享 GUILD_SESSION），避免多线程并发触发
    requests.Session cookie 写入竞态。任何网络异常向上抛出，由调用方决定
    是否忽略（warm-up 单个 URL 失败不致命）。
    """
    return requests.get(url, headers=headers, timeout=15)


def _serialize_session_cookies(session):
    """将 session 的 cookie 序列化为 'k=v; k=v' 字符串。"""
    return "; ".join(f"{c.name}={c.value}" for c in session.cookies)


def _save_guild_cookie_str(cookie_str):
    """将公会完整 Cookie 字符串保存到 guild_cookie.txt。"""
    with open(GUILD_COOKIE_STR_FILE, "w", encoding="utf-8") as f:
        f.write(cookie_str)


def _prompt_guild_cookie():
    """回退方案：提示用户从浏览器复制完整 Cookie 粘贴并加载到 session。"""
    global GUILD_COOKIE_STR
    print()
    print("=" * 50)
    print("  手动粘贴公会后台 Cookie")
    print("=" * 50)
    print("QR 登录 warm-up 后仍无法访问 MCN 公会后台，请手动获取 Cookie：")
    print("  1. 用具有星屿领域StarRealm 公会管理权限的账号登录")
    print("     https://link.bilibili.com/")
    print("  2. 进入公会管理后台页面")
    print("  3. 浏览器按 F12 → Network → 刷新页面")
    print("  4. 点任意请求，复制 Request Headers 中的完整 Cookie 值")
    print("  5. 粘贴到下方（一行，不要换行）")
    print("=" * 50)
    cookie = input("粘贴 Cookie: ").strip()
    if not cookie:
        raise RuntimeError("未输入 Cookie，无法继续")
    with open(GUILD_COOKIE_STR_FILE, "w", encoding="utf-8") as f:
        f.write(cookie)
    GUILD_COOKIE_STR = cookie
    # 同步写入 session
    for pair in cookie.split(";"):
        pair = pair.strip()
        if "=" in pair:
            name, value = pair.split("=", 1)
            GUILD_SESSION.cookies.set(name, value, domain=".bilibili.com")
    print(f"Cookie已保存到 {os.path.basename(GUILD_COOKIE_STR_FILE)}")


def _ensure_login(session, cookie_file, label):
    """确保 session 已登录：优先用本地缓存 Cookie，失效则终端扫码登录。"""
    if _load_cookies(session, cookie_file):
        nav = _api_get(session, NAV_URL)
        if nav.get("code") == 0 and nav["data"].get("isLogin"):
            print(f"使用缓存登录{label}: {nav['data']['uname']}")
            return
        print(f"{label}缓存Cookie已过期，需要重新登录")
    _qr_login(session, cookie_file, label)


def _qr_login(session, cookie_file, label):
    """终端打印二维码，轮询扫码状态，登录后缓存 Cookie。"""
    print(f"\n请使用B站App扫描下方二维码登录{label}账号（{QR_TIMEOUT}秒内有效）")
    print("-" * 50)

    resp = _api_get(session, QR_GENERATE_URL)
    if resp.get("code") != 0:
        raise RuntimeError(f"获取二维码失败: {resp.get('message', '未知错误')}")
    qr_url = resp["data"]["url"]
    qrcode_key = resp["data"]["qrcode_key"]

    qr = qrcode.QRCode(border=1)
    qr.add_data(qr_url)
    qr.print_ascii(tty=False)
    print("-" * 50)

    deadline = time.time() + QR_TIMEOUT
    while time.time() < deadline:
        time.sleep(QR_POLL_INTERVAL)
        resp = _api_get(session, QR_POLL_URL, params={"qrcode_key": qrcode_key})
        status = resp.get("data", {}).get("code")
        if status == QR_WAITING:
            continue
        if status == QR_SCANNED:
            print("\r已扫码，请在手机上确认登录...        ", end="", flush=True)
            continue
        if status == QR_EXPIRED:
            raise RuntimeError("二维码已过期，请重新运行")
        if status == 0:
            # 登录成功：Cookie 在 set-cookie 中，poll 响应 data.url 亦带回登录态
            _capture_login_cookies(session, resp, qrcode_key)
            nav = _api_get(session, NAV_URL)
            if nav.get("code") == 0:
                print(f"\r{label}登录成功: {nav['data']['uname']}          ")
            else:
                raise RuntimeError(f"{label}登录状态验证失败，请重试")
            _save_cookies(session, cookie_file)
            return
        raise RuntimeError(f"扫码登录异常: code={status} {resp.get('data', {}).get('message', '')}")
    raise RuntimeError(f"{label}扫码超时，请重新运行")


def _capture_login_cookies(session, poll_resp, qrcode_key):
    """从 poll 响应中捕获登录 Cookie 到 session。

    B站 poll 成功时通过 set-cookie 头下发 SESSDATA/bili_jct/DedeUserID，
    requests 会自动写入 session.cookies；额外从 data.url 解析兜底。
    """
    # requests 已自动解析 set-cookie 到 session.cookies，此处无需额外处理。
    # 若服务端未通过 set-cookie 下发（仅返回 url），则从 url 查询参数兜底。
    login_url = poll_resp.get("data", {}).get("url", "")
    if login_url and "SESSDATA" not in {c.name for c in session.cookies}:
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(login_url).query)
        for name in ("SESSDATA", "bili_jct", "DedeUserID"):
            if name in qs and qs[name]:
                session.cookies.set(name, qs[name][0], domain=".bilibili.com")


def _save_cookies(session, cookie_file):
    cookies = {}
    for c in session.cookies:
        cookies[c.name] = {
            "value": c.value,
            "domain": c.domain,
            "path": c.path,
            "secure": c.secure,
        }
    with open(cookie_file, "w", encoding="utf-8") as f:
        json.dump(cookies, f, ensure_ascii=False, indent=2)
    print(f"Cookie已保存到 {os.path.basename(cookie_file)}")


def _load_cookies(session, cookie_file):
    if not os.path.exists(cookie_file):
        return False
    try:
        with open(cookie_file, "r", encoding="utf-8") as f:
            cookies = json.load(f)
        for name, info in cookies.items():
            session.cookies.set(
                name,
                info["value"],
                domain=info.get("domain", ""),
                path=info.get("path", "/"),
                secure=info.get("secure", False),
            )
        return bool(cookies)
    except (json.JSONDecodeError, KeyError):
        return False


def get_following_uids():
    following = {}
    page = 1
    while True:
        print(f"\r正在获取关注列表... 第 {page} 页", end="", flush=True)
        resp = _api_get(
            SESSION,
            "https://api.bilibili.com/x/relation/followings",
            params={"vmid": MY_UID, "pn": page, "ps": 50, "order": "desc"},
        )
        if resp["code"] != 0:
            # 非法终止码意味着出错（登录失效/限流/接口异常等），不应静默 break 返回
            # 截断列表——否则 main.py 会把缺失的 UID 误判为"需要取关"开始取关真实
            # 关注的人。抛出异常，由 main.py 捕获并决定是否继续，避免数据损坏。
            print(f"\n获取关注列表失败: code={resp.get('code')} "
                  f"{resp.get('message', '未知错误')}")
            raise RuntimeError(
                f"获取关注列表失败: code={resp.get('code')} "
                f"{resp.get('message', '未知错误')}，已获取 {len(following)} 个关注（第 {page} 页）"
            )
        data = resp["data"]
        for item in data.get("list", []):
            following[str(item["mid"])] = item["uname"]
        total = data.get("total", 0)
        if page * 50 >= total:
            break
        page += 1
        time.sleep(0.5)

    print(f"\r已获取 {len(following)} 个关注")
    return following


GUILD_ANCHOR_URL = "https://api.live.bilibili.com/xlive/mcn-interface/v1/mcn_mng/GetAnchorList"

LIVE_API_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Referer": "https://live.bilibili.com/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 非星屿领域StarRealm主播的运营经纪人关键词。
# staff_uname 命中以下任一关键词的主播归属其他接收方，排除；
# 未命中（含缺失）则视为星屿领域StarRealm旗下主播，保留。
# 与 星光分配工具 的归属判定规则保持一致。
OTHER_AGENT_KEYWORDS = ("三文鱼", "艾尔", "可乐")


def get_guild_streamers(page_size=50):
    """从B站公会后台 API 实时获取星屿领域StarRealm旗下主播列表。

    需先调用 get_guild_streamers_login() 加载公会后台账号 Cookie。
    公会后台账号需具有星屿领域StarRealm公会（MCN）管理权限，与关注同步账号相互独立。
    公会内进一步按运营经纪人(staff_uname)筛选：命中"三文鱼/艾尔/可乐"
    的主播归属其他接收方，排除；其余(含缺失)为星屿领域StarRealm旗下主播。

    返回 {uid_str: uname} 字典。
    """
    if not GUILD_COOKIE_STR and not GUILD_SESSION.cookies:
        raise RuntimeError("公会后台 Cookie 未加载，请先调用 get_guild_streamers_login()")

    # 优先用 session（含 warm-up 后的完整 cookie 集），否则用手动粘贴的字符串
    use_session = bool(GUILD_SESSION.cookies)
    headers = {**LIVE_API_HEADERS}
    if not use_session:
        headers["Cookie"] = GUILD_COOKIE_STR
    today = datetime.now()
    start_date = (today - timedelta(days=29)).strftime("%Y%m%d")
    end_date = today.strftime("%Y%m%d")

    streamers = {}
    skipped = 0
    page = 1
    total_pages = 1
    while page <= total_pages:
        print(f"\r正在获取公会主播列表... 第 {page} 页", end="", flush=True)
        params = {
            "search": "",
            "search_type": "2",
            "order_by": "",
            "order_type": "",
            "is_new": "0",
            "top_star_level": "",
            "time_range": "20",
            "start_date": start_date,
            "end_date": end_date,
            "all_data": "1",
            "page": str(page),
            "page_size": str(page_size),
        }
        if use_session:
            resp = GUILD_SESSION.get(GUILD_ANCHOR_URL, params=params, headers=headers, timeout=30)
        else:
            resp = requests.get(GUILD_ANCHOR_URL, params=params, headers=headers, timeout=30)
        data = resp.json()
        if data.get("code") != 0:
            print(f"\n获取公会主播列表失败: code={data.get('code')} "
                  f"{data.get('message', '未知错误')}")
            print("请确认公会后台账号具有星屿领域StarRealm公会管理权限")
            print("若 Cookie 已过期，请删除 guild_cookies.json / guild_cookie.txt 后重新运行")
            break
        page_data = data.get("data") or {}
        items = page_data.get("items", []) or []
        total_pages = int(page_data.get("page", 1))
        for item in items:
            uid = str(item["uid"])
            uname = item.get("uname") or f"用户{uid}"
            staff_uname = item.get("staff_uname") or ""
            if any(kw in staff_uname for kw in OTHER_AGENT_KEYWORDS):
                skipped += 1
                continue
            streamers[uid] = uname
        if not items:
            break
        page += 1
        time.sleep(0.5)

    print(f"\r已获取 {len(streamers)} 个星屿领域StarRealm主播"
          f"（跳过 {skipped} 个其他接收方主播）" + " " * 20)
    return streamers


def unfollow_user(uid):
    return _modify_relation(uid, act=2)


def follow_user(uid):
    return _modify_relation(uid, act=1)


# 并发关注/取关的速率控制参数。
# 取关/关注是写操作，并发时仍需控制速率避免风控。
# B站批量接口 /x/relation/batch/modify 仅支持关注(1)与拉黑(5)，不支持取关(2)，
# 故无法用批量接口统一处理关注与取关；改用 ThreadPoolExecutor 并发 + 每个
# worker 内保留间隔的方式，max_workers=3，单 worker 间隔 RELATION_INTERVAL_S
# （3 个 worker 并发，整体速率约 3/RELATION_INTERVAL_S 个请求/秒）。
RELATION_MAX_WORKERS = 3
RELATION_INTERVAL_S = 1.5


def _modify_relation(uid, act, delay=REQUEST_INTERVAL):
    if delay:
        time.sleep(delay)
    resp = SESSION.post(
        "https://api.bilibili.com/x/relation/modify",
        data={"fid": uid, "act": act, "csrf": BILI_JCT, "re_src": 11},
        headers=HEADERS,
        timeout=15,
    )
    return resp.json()


def modify_relations_batch(uids, act, on_result=None):
    """并发执行关注(act=1)/取关(act=2)操作。

    使用 ThreadPoolExecutor(max_workers=RELATION_MAX_WORKERS) 并发，每个 worker
    内保留 RELATION_INTERVAL_S 间隔控制速率，避免风控。比原串行方案
    （每次严格 sleep REQUEST_INTERVAL=2s）整体耗时显著缩短。

    on_result(uid, result): 每个 UID 操作完成后的回调，供调用方更新进度展示。
    返回 (ok_count, fail_count, results) —— results 为 {uid_str: result_json}。
    """
    results = {}
    ok_count = 0
    fail_count = 0
    uid_list = [str(u) for u in uids]

    def _worker(uid):
        # 每个 worker 内保留间隔；首任务也 sleep 以平滑整体速率
        result = _modify_relation(uid, act, delay=RELATION_INTERVAL_S)
        return uid, result

    with ThreadPoolExecutor(max_workers=RELATION_MAX_WORKERS) as executor:
        futures = {executor.submit(_worker, uid): uid for uid in uid_list}
        for future in as_completed(futures):
            uid = futures[future]
            try:
                _, result = future.result()
            except Exception as e:
                result = {"code": -1, "message": str(e)}
            results[uid] = result
            if result.get("code") == 0:
                ok_count += 1
            else:
                fail_count += 1
            if on_result is not None:
                try:
                    on_result(uid, result)
                except Exception:
                    pass  # 回调异常不应影响后续操作

    return ok_count, fail_count, results


def _api_get(session, url, params=None):
    # 统一超时，避免调用方未传 timeout 时请求无限挂起
    resp = session.get(url, params=params, headers=HEADERS, timeout=15)
    return resp.json()


def _random_hex(n):
    """生成长度为 n 的随机十六进制字符串。"""
    import secrets
    return secrets.token_hex(n // 2)


def _random_digits(n):
    """生成长度为 n 的随机数字字符串。"""
    import secrets
    return "".join(str(secrets.randbelow(10)) for _ in range(n))