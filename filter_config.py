import json
import os


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "filter_config.json")


def load_filter_config():
    """加载过滤配置，返回排除的UID集合"""
    if not os.path.exists(CONFIG_FILE):
        return set()

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
        exclude_uids = config.get("exclude_uids", [])
        exclude_set = set(str(uid).strip() for uid in exclude_uids if str(uid).strip())
        if exclude_set:
            print(f"已加载过滤规则: 排除 {len(exclude_set)} 个用户")
        return exclude_set
    except (json.JSONDecodeError, KeyError) as e:
        print(f"警告: 过滤配置文件解析失败 ({e})，将忽略过滤规则")
        return set()


def add_exclude_uid(uid):
    """向配置文件中添加一个排除UID"""
    config = _read_config()
    uid_str = str(uid)
    if uid_str not in config.get("exclude_uids", []):
        config.setdefault("exclude_uids", []).append(uid_str)
        _write_config(config)
        print(f"已将 {uid_str} 加入过滤列表")


def remove_exclude_uid(uid):
    """从配置文件中移除一个排除UID"""
    config = _read_config()
    uid_str = str(uid)
    exclude_list = config.get("exclude_uids", [])
    if uid_str in exclude_list:
        exclude_list.remove(uid_str)
        _write_config(config)
        print(f"已将 {uid_str} 从过滤列表移除")


def _read_config():
    if not os.path.exists(CONFIG_FILE):
        return {"description": "", "exclude_uids": []}
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_config(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
