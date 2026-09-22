# benchmark/evaluate.py

import argparse
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

from loader import load_task, list_tasks, normalize_repo_names
from repo_config import get_repo_config


PRED_DIR = Path("../predictions")
RESULTS_DIR = Path("../results")
WORKSPACE_DIR = Path("../workspace")
DOCKER_IMAGE = "qml-bench"
KEEP_WORKSPACE = False


def _metadata_command_executables(task) -> List[str]:
    commands = (
        task.metadata.get("correctness_test_commands", [])
        + task.metadata.get("performance_test_commands", [])
    )

    executables = []
    seen = set()
    for command in commands:
        try:
            parts = shlex.split(command)
        except ValueError:
            parts = command.split()

        if not parts:
            continue

        name = Path(parts[0]).name
        if name and name not in seen:
            executables.append(name)
            seen.add(name)

    return executables


def docker_environment_args(task) -> List[str]:
    env_args = []

    if task.repo == "libjpeg":
        targets = _metadata_command_executables(task)
        if targets:
            env_args.extend(["-e", f"LIBJPEG_TARGETS={' '.join(targets)}"])

    return env_args


def _copy_named_binaries(search_root: Path, names: List[str], bins_dir: Path) -> int:
    copied_count = 0

    if not search_root.exists():
        print(f"⚠️ build 目录不存在: {search_root}")
        return copied_count

    for name in names:
        candidates = [p for p in search_root.rglob(name) if p.is_file()]

        if not candidates:
            print(f"   ⚠️ 文件不存在: {name}")
            continue

        src = candidates[0]
        dst = bins_dir / name
        shutil.copy2(src, dst)
        print(f"   ✅ 已保存: {name} ({src.relative_to(search_root)})")
        copied_count += 1

    return copied_count


def save_bin_files(repo_path: Path, task) -> Path:
    bins_dir = Path("../bins") / task.task_id
    bins_dir.mkdir(parents=True, exist_ok=True)

    repo_config = get_repo_config(task.repo)
    repo = task.repo
    module = task.metadata.get("module", "")

    files_to_save = []

    if repo == "opencv":
        if module == "core":
            files_to_save = [
                "opencv_test_core",
                "opencv_perf_core"
            ]
        elif module == "imgproc":
            files_to_save = [
                "opencv_test_imgproc",
                "opencv_perf_imgproc"
            ]
        else:
            print(f"⚠️ 未知的 OpenCV 模块: {module}")
            return bins_dir
    elif repo == "ncnn":
        files_to_save = [
            f"test_{task.operator}",
            f"perf_{task.operator}",
        ]
    elif repo == "libjpeg":
        files_to_save = _metadata_command_executables(task)
        if not files_to_save:
            print("⚠️ libjpeg 任务没有 correctness/performance 命令，无法推导 bin 文件")
            return bins_dir

    build_bin_dir = repo_path / repo_config.build_bin_dir
    copied_count = _copy_named_binaries(build_bin_dir, files_to_save, bins_dir)

    print(f"\n📁 Bin 文件已保存到: {bins_dir}")
    print(f"   共保存 {copied_count}/{len(files_to_save)} 个文件")

    return bins_dir


def check_git_diff_and_export_patch(repo_path: Path, patch_file: Path) -> Tuple[bool, str]:
    if not repo_path.exists():
        return False, "工作区不存在"

    # 检查工作区相对于基准 commit 的变更
    # 获取初始提交 HEAD（在 replace 阶段只初始化了一个基准 commit）
    try:
        # 获取未暂存和已暂存的全部变更对比 HEAD
        status_result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            check=True
        )
        diff_head_result = subprocess.run(
            ["git", "diff", "HEAD"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            check=True
        )
    except subprocess.CalledProcessError as e:
        return False, f"Git 检查失败: {e.stderr}"

    has_changes = bool(status_result.stdout.strip() or diff_head_result.stdout.strip())

    if not has_changes:
        return False, "无代码改动"

    patch_file.parent.mkdir(parents=True, exist_ok=True)

    # 生成相对于初始基线的 diff patch
    # 首先把未跟踪的文件处理一下或者直接生成完整 diff
    patch_content = diff_head_result.stdout

    # 如果有新未跟踪文件，git diff HEAD 不包含它们，可先 git add -N 或者通过 git diff 捕获
    subprocess.run(["git", "add", "-A", "--intent-to-add"], cwd=repo_path, capture_output=True)
    full_diff = subprocess.run(
        ["git", "diff", "HEAD"],
        cwd=repo_path,
        capture_output=True,
        text=True
    ).stdout

    patch_file.write_text(full_diff, encoding="utf-8")
    print(f"✅ 补丁已导出: {patch_file}")
    return True, ""


def run_docker(repo_path: Path, task, docker_image: str = DOCKER_IMAGE) -> Dict[str, Any]:
    try:
        subprocess.run(["docker", "--version"], capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": "Docker 不可用或未安装"
        }

    check_image = subprocess.run(
        ["docker", "image", "inspect", docker_image],
        capture_output=True,
        text=True
    )

    if check_image.returncode != 0:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Docker 镜像不存在: {docker_image}\n请先构建: docker build -t {docker_image} ."
        }

    try:
        repo_config = get_repo_config(task.repo)
        entrypoint = repo_config.entrypoint_for(task)
    except ValueError as e:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": str(e)
        }

    try:
        result = subprocess.run(
            [
                "docker",
                "run",
                "--net=none",
                "--rm",
                "--entrypoint",
                entrypoint,
                *docker_environment_args(task),
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "-v",
                f"{repo_path.resolve()}:{repo_config.mount_path}",
                "-w",
                repo_config.mount_path,
                docker_image
            ],
            capture_output=True,
            text=True,
            timeout=300
        )
        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr
        }
    except subprocess.TimeoutExpired:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": "Docker 运行超时 (300s)"
        }
    except Exception as e:
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Docker 运行失败: {e}"
        }


def evaluate_task(
    task_name: str,
    workspace_root: Path = WORKSPACE_DIR,
    pred_dir: Path = PRED_DIR,
    docker_image: str = DOCKER_IMAGE,
    keep_workspace: bool = KEEP_WORKSPACE
) -> Dict[str, Any]:
    print(f"\n{'=' * 60}")
    print(f"Evaluating: {task_name}")
    print(f"{'=' * 60}")

    try:
        task = load_task(task_name)
    except Exception as e:
        print(f"❌ 加载任务失败: {e}")
        return {
            "task": task_name,
            "status": "task_not_found",
            "score": 0,
            "error": str(e)
        }

    repo_path = workspace_root / task.task_id / task.repo
    patch_file = pred_dir / f"{task_name}.patch"

    if not repo_path.exists():
        print(f"❌ 工作区不存在: {repo_path}")
        return {
            "task": task_name,
            "task_id": task.task_id,
            "repo": task.repo,
            "source_arch": task.source_arch,
            "target_arch": task.target_arch,
            "operator": task.operator,
            "status": "missing_workspace",
            "score": 0,
            "error": f"Workspace not found: {repo_path}"
        }

    # 检查工作区代码变更并导出 patch
    has_changes, msg = check_git_diff_and_export_patch(repo_path, patch_file)

    if not has_changes:
        print(f"⚠️ 工作区无改动，跳过评估: {task_name}")
        return {
            "task": task_name,
            "task_id": task.task_id,
            "repo": task.repo,
            "source_arch": task.source_arch,
            "target_arch": task.target_arch,
            "operator": task.operator,
            "status": "no_changes",
            "score": 0,
            "error": msg or "No changes in workspace"
        }

    try:
        print("\n运行 Docker 评估...")
        result = run_docker(repo_path, task, docker_image=docker_image)
        passed = result["returncode"] == 0

        if passed:
            print("\n保存 Bin 文件...")
            save_bin_files(repo_path, task)
        else:
            print("\n跳过 Bin 保存: 编译失败，未生成完整可执行文件")

        evaluation_result = {
            "task": task_name,
            "task_id": task.task_id,
            "repo": task.repo,
            "source_arch": task.source_arch,
            "target_arch": task.target_arch,
            "operator": task.operator,
            "status": "passed" if passed else "failed",
            "score": 1 if passed else 0,
            "returncode": result["returncode"],
            "stdout": result["stdout"],
            "stderr": result["stderr"]
        }

        print(f"\n✅ 编译完成: {'PASSED' if passed else 'FAILED'}")
        return evaluation_result

    finally:
        if not keep_workspace and repo_path.exists():
            print("\n清理工作区...")
            shutil.rmtree(repo_path.parent)
        else:
            print(f"\nℹ️ 保留工作区: {repo_path}")


def save_results(results: List[Dict], output_file: Path) -> Dict[str, Any]:
    output_file.parent.mkdir(parents=True, exist_ok=True)

    total_tasks = len(results)
    passed = sum(1 for r in results if r.get("score", 0) == 1)
    failed = sum(1 for r in results if r.get("status") == "failed")
    no_changes = sum(1 for r in results if r.get("status") == "no_changes")
    missing_ws = sum(1 for r in results if r.get("status") == "missing_workspace")
    errors = sum(1 for r in results if r.get("status") not in ("passed", "failed", "no_changes", "missing_workspace"))

    summary = {
        "total_tasks": total_tasks,
        "passed": passed,
        "failed": failed,
        "no_changes": no_changes,
        "missing_workspace": missing_ws,
        "errors": errors,
        "score": passed,
        "score_percentage": round(passed / total_tasks * 100, 2) if total_tasks > 0 else 0,
        "results": results
    }

    output_file.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    print(f"\n✅ 结果已保存: {output_file}")
    return summary


def print_summary(summary: Dict[str, Any]):
    print("\n" + "=" * 80)
    print(f"📊 评估完成!")
    print(f"   总任务: {summary['total_tasks']}")
    print(f"   通过: {summary['passed']}")
    print(f"   失败: {summary['failed']}")
    print(f"   无改动: {summary['no_changes']}")
    print(f"   工作区缺失: {summary['missing_workspace']}")
    print(f"   错误: {summary['errors']}")
    print(f"   得分: {summary['score']}/{summary['total_tasks']} ({summary['score_percentage']}%)")
    print("=" * 80)


def main():
    global PRED_DIR, DOCKER_IMAGE, KEEP_WORKSPACE, RESULTS_DIR, WORKSPACE_DIR

    parser = argparse.ArgumentParser(
        description="评估工作区改动并执行 Docker 编译",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 评估所有工作区任务
  python evaluate.py

  # 评估特定任务
  python evaluate.py --task opencv_arm_riscv_absdiff

  # 保留工作区
  python evaluate.py --keep-workspace
        """
    )
    parser.add_argument(
        "--task", "-t",
        help="指定评估的任务名称"
    )
    parser.add_argument(
        "--keep-workspace", "-k",
        action="store_true",
        help="保留工作区（调试用）"
    )
    parser.add_argument(
        "--workspace", "-w",
        type=Path,
        default=WORKSPACE_DIR,
        help=f"工作区根目录（默认: {WORKSPACE_DIR}）"
    )
    parser.add_argument(
        "--predictions", "-p",
        type=Path,
        default=PRED_DIR,
        help=f"补丁保存目录（默认: {PRED_DIR}）"
    )
    parser.add_argument(
        "--output", "-o",
        type=Path,
        default=None,
        help="结果输出文件（默认: ../results/evaluation_results.json）"
    )
    parser.add_argument(
        "--docker-image", "-d",
        default=DOCKER_IMAGE,
        help=f"Docker 镜像名（默认: {DOCKER_IMAGE}）"
    )
    parser.add_argument(
        "--repo", "-r",
        action="append",
        help="只检索指定仓库名下的任务；可重复使用，也支持逗号分隔"
    )

    args = parser.parse_args()

    PRED_DIR = args.predictions
    DOCKER_IMAGE = args.docker_image
    KEEP_WORKSPACE = args.keep_workspace
    WORKSPACE_DIR = args.workspace
    output_file = args.output if args.output else RESULTS_DIR / "evaluation_results.json"

    PRED_DIR.mkdir(parents=True, exist_ok=True)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    repo_filters = normalize_repo_names(args.repo)
    if args.task:
        tasks = [args.task]
    else:
        tasks = list_tasks(repo_names=repo_filters)

    if not tasks:
        print("⚠️ 未找到匹配的任务")
        return

    print(f"找到 {len(tasks)} 个任务")
    print(f"Docker 镜像: {DOCKER_IMAGE}")
    print(f"工作区目录: {WORKSPACE_DIR}")
    print(f"补丁目录: {PRED_DIR}")
    print(f"输出文件: {output_file}")
    if KEEP_WORKSPACE:
        print("⚠️ 工作区将保留")
    print()

    # 清理 bins 目录
    bins_dir = Path("../bins")
    if bins_dir.exists():
        print(f"🧹 清理旧 bin 目录: {bins_dir}")
        shutil.rmtree(bins_dir)
    bins_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for task_name in tasks:
        res = evaluate_task(
            task_name,
            workspace_root=WORKSPACE_DIR,
            pred_dir=PRED_DIR,
            docker_image=DOCKER_IMAGE,
            keep_workspace=KEEP_WORKSPACE
        )
        results.append(res)
        status = res.get("status", "unknown")
        score = res.get("score", 0)
        print(f"  → {task_name}: {status} (score: {score})")

    summary = save_results(results, output_file)
    print_summary(summary)


if __name__ == "__main__":
    main()
