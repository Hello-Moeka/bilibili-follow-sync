import json
import os
import time
import requests
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COOKIE_FILE = os.path.join(SCRIPT_DIR, "bilibili_cookies.json")

SESSION = requests.Session()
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


def login():
    global MY_UID, BILI_JCT

    if _load_cookies():
        resp = _api_get("https://api.bilibili.com/x/web-interface/nav")
        if resp.get("code") == 0 and resp["data"].get("isLogin"):
            MY_UID = str(resp["data"]["mid"])
            uname = resp["data"]["uname"]
            for c in SESSION.cookies:
                if c.name == "bili_jct":
                    BILI_JCT = c.value
                    break
            print(f"使用缓存登录: {uname} (UID: {MY_UID})")
            return
        else:
            print("缓存Cookie已过期，需要重新登录")

    _login_with_qr()
    _save_cookies()


def _login_with_qr():
    global MY_UID, BILI_JCT

    options = webdriver.ChromeOptions()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])

    print("正在启动浏览器...")
    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()), options=options
    )
    driver.execute_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )

    driver.get("https://www.bilibili.com/")
    print("\n请在浏览器中使用B站App扫码登录...")

    while True:
        time.sleep(2)
        cookies = driver.get_cookies()
        sessdata = None
        bili_jct = None
        dedeuserid = None
        for c in cookies:
            if c["name"] == "SESSDATA":
                sessdata = c["value"]
            elif c["name"] == "bili_jct":
                bili_jct = c["value"]
            elif c["name"] == "DedeUserID":
                dedeuserid = c["value"]

        if sessdata and bili_jct and dedeuserid and dedeuserid != "0":
            break

    for c in cookies:
        SESSION.cookies.set(c["name"], c["value"], domain=c.get("domain", ""))

    BILI_JCT = bili_jct
    MY_UID = dedeuserid

    driver.quit()

    nav = _api_get("https://api.bilibili.com/x/web-interface/nav")
    if nav["code"] == 0:
        uname = nav["data"]["uname"]
        print(f"登录成功: {uname} (UID: {MY_UID})")
    else:
        raise RuntimeError("登录状态验证失败，请重试")


def _save_cookies():
    cookies = {}
    for c in SESSION.cookies:
        cookies[c.name] = {
            "value": c.value,
            "domain": c.domain,
            "path": c.path,
            "secure": c.secure,
        }
    with open(COOKIE_FILE, "w", encoding="utf-8") as f:
        json.dump(cookies, f, ensure_ascii=False, indent=2)
    print(f"Cookie已保存到 {COOKIE_FILE}")


def _load_cookies():
    if not os.path.exists(COOKIE_FILE):
        return False
    try:
        with open(COOKIE_FILE, "r", encoding="utf-8") as f:
            cookies = json.load(f)
        for name, info in cookies.items():
            SESSION.cookies.set(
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
            f"https://api.bilibili.com/x/relation/followings",
            params={"vmid": MY_UID, "pn": page, "ps": 50, "order": "desc"},
        )
        if resp["code"] != 0:
            print(f"\n获取关注列表失败: {resp.get('message', '未知错误')}")
            break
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


def unfollow_user(uid):
    return _modify_relation(uid, act=2)


def follow_user(uid):
    return _modify_relation(uid, act=1)


def _modify_relation(uid, act):
    time.sleep(REQUEST_INTERVAL)
    resp = SESSION.post(
        "https://api.bilibili.com/x/relation/modify",
        data={"fid": uid, "act": act, "csrf": BILI_JCT, "re_src": 11},
        headers=HEADERS,
    )
    return resp.json()


def _api_get(url, params=None):
    resp = SESSION.get(url, params=params, headers=HEADERS)
    return resp.json()
