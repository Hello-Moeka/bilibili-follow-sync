import os
import sys

from excel_reader import find_excel_file, read_target_uids
import bilibili_client as bl


def progress_bar(current, total, width=30):
    filled = int(width * current / total) if total else width
    bar = "█" * filled + "░" * (width - filled)
    return f"[{bar}] {current}/{total}"


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))

    # 1. 读取 Excel
    print("=" * 50)
    print("  B站关注同步工具")
    print("=" * 50)
    excel_path = find_excel_file(script_dir)
    target_uids, uid_to_name = read_target_uids(excel_path)
    target_set = set(target_uids)

    if not target_set:
        print("Excel 中没有有效 UID，程序退出")
        return

    # 2. 扫码登录
    print()
    bl.login()

    # 3. 获取当前关注列表
    print()
    following = bl.get_following_uids()
    following_set = set(following.keys())

    # 4. 对比生成增减列表
    to_follow = target_set - following_set
    to_unfollow = following_set - target_set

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

    # 先取关
    if to_unfollow:
        print("\n--- 取消关注 ---")
        unfollow_list = sorted(to_unfollow)
        for i, uid in enumerate(unfollow_list, 1):
            bar = progress_bar(i, len(unfollow_list))
            name = following.get(uid, f"用户{uid}")
            result = bl.unfollow_user(uid)
            if result.get("code") == 0:
                unfollow_ok += 1
                print(f"  {bar} ✅ 已取关 [{uid}] {name}")
            else:
                unfollow_fail += 1
                msg = result.get("message", "未知错误")
                print(f"  {bar} ❌ 取关失败 [{uid}] {name}: {msg}")

    # 再关注
    if to_follow:
        print("\n--- 新增关注 ---")
        follow_list = sorted(to_follow)
        for i, uid in enumerate(follow_list, 1):
            bar = progress_bar(i, len(follow_list))
            name = uid_to_name.get(uid, f"用户{uid}")
            result = bl.follow_user(uid)
            if result.get("code") == 0:
                follow_ok += 1
                print(f"  {bar} ✅ 已关注 [{uid}] {name}")
            else:
                follow_fail += 1
                msg = result.get("message", "未知错误")
                print(f"  {bar} ❌ 关注失败 [{uid}] {name}: {msg}")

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
