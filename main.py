import sys
import threading

from filter_config import load_filter_config
import bilibili_client as bl


def progress_bar(current, total, width=30):
    filled = int(width * current / total) if total else width
    bar = "█" * filled + "░" * (width - filled)
    return f"[{bar}] {current}/{total}"


def main():
    # 1. 登录公会后台账号（扫码，获取星屿领域StarRealm主播列表用）
    print("=" * 50)
    print("  B站关注同步工具")
    print("=" * 50)
    print("\n[1/2] 公会后台账号")
    bl.get_guild_streamers_login()

    # 2. 登录关注同步账号（扫码）
    print()
    print("[2/2] 关注同步账号")
    bl.login()

    # 3. 获取星屿领域StarRealm旗下主播列表（实时从公会后台 API 拉取）
    print()
    streamers = bl.get_guild_streamers()
    target_uids = list(streamers.keys())
    uid_to_name = streamers
    target_set = set(target_uids)

    if not target_set:
        print("公会主播列表为空，程序退出")
        return

    # 3. 获取当前关注列表
    print()
    following = bl.get_following_uids()
    following_set = set(following.keys())

    # 4. 加载过滤规则
    print()
    exclude_set = load_filter_config()
    # 从关注/取关列表中排除被过滤的用户
    to_follow = target_set - following_set - exclude_set
    to_unfollow = following_set - target_set - exclude_set

    # 计算被过滤跳过的用户（仅用于展示）
    filtered_in_target = exclude_set & target_set
    filtered_in_following = exclude_set & following_set
    all_filtered = exclude_set & (target_set | following_set)

    print()
    print("=" * 50)
    print("  操作预览")
    print("=" * 50)

    if to_follow:
        print(f"\n  ➕ 新增关注 ({len(to_follow)}个):")
        for uid in sorted(to_follow):
            name = uid_to_name.get(uid, f"用户{uid}")
            print(f"    [{uid}] {name}")
    else:
        print("\n  ➕ 无需新增关注")

    if to_unfollow:
        print(f"\n  ➖ 取消关注 ({len(to_unfollow)}个):")
        for uid in sorted(to_unfollow):
            name = following.get(uid, f"用户{uid}")
            print(f"    [{uid}] {name}")
    else:
        print("\n  ➖ 无需取消关注")

    if all_filtered:
        print(f"\n  🚫 过滤用户 ({len(all_filtered)}个，已跳过):")
        for uid in sorted(all_filtered):
            name = uid_to_name.get(uid) or following.get(uid) or f"用户{uid}"
            reason_parts = []
            if uid in filtered_in_target:
                reason_parts.append("在Excel中→跳过关注")
            if uid in filtered_in_following:
                reason_parts.append("已关注→跳过取关")
            reason = "，".join(reason_parts)
            print(f"    [{uid}] {name}  ({reason})")

    if not to_follow and not to_unfollow:
        print("\n关注列表已与 Excel 一致，无需操作")
        return

    print()
    print(f"  📊 合计: +{len(to_follow)} 关注 / -{len(to_unfollow)} 取关")
    print("=" * 50)

    # 5. 用户确认
    confirm = input("\n是否继续执行? (y/n): ").strip().lower()
    if confirm not in ("y", "yes"):
        print("已取消操作")
        return

    # 6. 执行操作
    print()
    print("=" * 50)
    print("  开始执行")
    print("=" * 50)

    unfollow_ok = 0
    unfollow_fail = 0
    follow_ok = 0
    follow_fail = 0

    # 先取关（并发，max_workers=3，每个 worker 内保留间隔避免风控）
    if to_unfollow:
        print("\n--- 取消关注 ---")
        unfollow_list = sorted(to_unfollow)
        total = len(unfollow_list)
        done_counter = [0]  # 用 list 包裹以便闭包内修改（int 不可变）
        lock = threading.Lock()

        def _on_unfollow(uid, result):
            nonlocal unfollow_ok, unfollow_fail
            name = following.get(uid, f"用户{uid}")
            # 共享计数器更新与打印同在锁内，保证递增原子 + 输出不交错
            with lock:
                done_counter[0] += 1
                bar = progress_bar(done_counter[0], total)
                if result.get("code") == 0:
                    unfollow_ok += 1
                    print(f"  {bar} ✅ 已取关 [{uid}] {name}")
                else:
                    unfollow_fail += 1
                    msg = result.get("message", "未知错误")
                    print(f"  {bar} ❌ 取关失败 [{uid}] {name}: {msg}")

        bl.modify_relations_batch(unfollow_list, act=2, on_result=_on_unfollow)

    # 再关注（并发，max_workers=3，每个 worker 内保留间隔避免风控）
    if to_follow:
        print("\n--- 新增关注 ---")
        follow_list = sorted(to_follow)
        total = len(follow_list)
        done_counter = [0]
        lock = threading.Lock()

        def _on_follow(uid, result):
            nonlocal follow_ok, follow_fail
            name = uid_to_name.get(uid, f"用户{uid}")
            with lock:
                done_counter[0] += 1
                bar = progress_bar(done_counter[0], total)
                if result.get("code") == 0:
                    follow_ok += 1
                    print(f"  {bar} ✅ 已关注 [{uid}] {name}")
                else:
                    follow_fail += 1
                    msg = result.get("message", "未知错误")
                    print(f"  {bar} ❌ 关注失败 [{uid}] {name}: {msg}")

        bl.modify_relations_batch(follow_list, act=1, on_result=_on_follow)

    # 7. 结果汇总
    print()
    print("=" * 50)
    print("  执行完成")
    print("=" * 50)
    print(f"  ➖ 取关: 成功 {unfollow_ok} / 失败 {unfollow_fail}")
    print(f"  ➕ 关注: 成功 {follow_ok} / 失败 {follow_fail}")
    print("=" * 50)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n操作已中断")
        sys.exit(0)
    except Exception as e:
        print(f"\n发生错误: {e}")
        sys.exit(1)
