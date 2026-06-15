import os
import glob
import openpyxl


def find_excel_file(directory=None):
    if directory is None:
        directory = os.path.dirname(os.path.abspath(__file__))
    patterns = ["*.xlsx", "*.xls"]
    for pattern in patterns:
        matches = glob.glob(os.path.join(directory, pattern))
        matches = [m for m in matches if not m.startswith("~$")]
        if matches:
            return matches[0]
    raise FileNotFoundError(f"在 {directory} 下未找到 Excel 文件 (.xlsx/.xls)")


def read_target_uids(filepath):
    wb = openpyxl.load_workbook(filepath)
    ws = wb.active

    headers = {}
    for col_idx, cell in enumerate(ws[1], 1):
        if cell.value is not None:
            headers[str(cell.value).strip()] = col_idx

    uid_col = headers.get("uid")
    name_col = headers.get("主播昵称")

    if uid_col is None:
        raise ValueError(f"Excel 表头未找到 'uid' 列，当前列名: {list(headers.keys())}")

    uid_list = []
    uid_to_name = {}

    for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        uid_val = row[uid_col - 1]
        if uid_val is None:
            continue
        try:
            uid = str(int(uid_val))
        except (ValueError, TypeError):
            uid = str(uid_val).strip()
        if not uid:
            continue

        uid_list.append(uid)
        name = str(row[name_col - 1]).strip() if name_col and row[name_col - 1] else ""
        uid_to_name[uid] = name if name else f"用户{uid}"

    print(f"从 '{os.path.basename(filepath)}' 读取到 {len(uid_list)} 个目标用户")
    return uid_list, uid_to_name
