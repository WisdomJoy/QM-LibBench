# benchmark/replace.py

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from loader import load_task, list_tasks, normalize_repo_names
from prepare import prepare_workspace


WORKSPACE_DIR = Path("../workspace")


def replace_task(task_name: str, workspace_root: Path = WORKSPACE_DIR) -> bool:
    print(f"\n{'=' * 60}")
    print(f"Replacing task workspace: {task_name}")
    print(f"{'=' * 60}")

    try:
        task = load_task(task_name)
        print(f"✅ 任务加载成功:")
        print(f"   仓库: {task.repo}")
        print(f"   源架构: {task.source_arch}")
        print(f"   目标架构: {task.target_arch}")
        print(f"   算子: {task.operator}")
        print(f"   Task ID: {task.task_id}")

        print("\n准备工作区与覆盖层替换...")
        repo_path, commit_id_start = prepare_workspace(task, workspace_root=workspace_root)
        print(f"✅ 工作区准备完成: {repo_path}")
        print(f"   基准 Commit: {commit_id_start[:8]}")
        return True

    except Exception as e:
        print(f"❌ 工作区准备失败: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(
        description="准备基准测试工作区并替换覆盖层",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 准备所有任务工作区
  python replace.py

  # 准备特定任务工作区
  python replace.py --task opencv_arm_riscv_absdiff

  # 按仓库过滤任务
  python replace.py --repo opencv

  # 列出可用任务
  python replace.py --list
        """
    )
    parser.add_argument(
        "--task", "-t",
        help="指定准备的任务名称"
    )
    parser.add_argument(
        "--repo", "-r",
        action="append",
        help="只检索指定仓库名下的任务；可重复使用，也支持逗号分隔"
    )
    parser.add_argument(
        "--list", "-l",
        action="store_true",
        help="列出所有匹配的任务"
    )
    parser.add_argument(
        "--workspace", "-w",
        type=Path,
        default=WORKSPACE_DIR,
        help=f"工作区根目录（默认: {WORKSPACE_DIR}）"
    )

    args = parser.parse_args()

    repo_filters = normalize_repo_names(args.repo)

    if args.list:
        tasks = list_tasks(repo_names=repo_filters)
        print(f"Found {len(tasks)} tasks:")
        for t in tasks:
            print(f"  {t}")
        return

    if args.task:
        tasks = [args.task]
    else:
        tasks = list_tasks(repo_names=repo_filters)

    if not tasks:
        print("⚠️ 未找到匹配的任务")
        return

    print(f"准备处理 {len(tasks)} 个任务的工作区")

    success_count = 0
    for task_name in tasks:
        if replace_task(task_name, workspace_root=args.workspace):
            success_count += 1

    print(f"\n完成: {success_count}/{len(tasks)} 个任务工作区准备成功")


if __name__ == "__main__":
    main()
