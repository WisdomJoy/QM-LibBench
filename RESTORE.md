# QM-LibBench 瘦身说明

上传时排除了两个可再生目录，共约 3.3G：

- `repo/` 上游库克隆（896M）
- `workspace/` 由 `benchmark/prepare.py` 从 repo/ 复制加 overlay 生成（2.4G）

保留下来的 agent 改动在 `patches/`，每个文件对应一个工作区。

## 基础仓库版本

恢复时按以下 commit 克隆：

| 仓库 | 地址 | commit |
|---|---|---|
| opencv | https://github.com/opencv/opencv.git | d8bc5b94b8 |
| ncnn | https://github.com/breezejh/ncnn.git | b7eb747af4 |
| libjpeg-turbo | https://github.com/WisdomJoy/libjpeg-turbo.git | 0615291887 |

克隆后放到 `repo/{opencv,ncnn,libjpeg}`。原目录里有完整 git 历史和分支，如果之后需要
`git log` 追溯，克隆时保留默认全量历史即可；工作区本身不需要历史。

## 恢复步骤

```bash
# 1. 克隆三个基础仓库到 repo/
git clone https://github.com/opencv/opencv.git repo/opencv
git -C repo/opencv checkout d8bc5b94b8
git clone https://github.com/breezejh/ncnn.git repo/ncnn
git -C repo/ncnn checkout b7eb747af4
git clone https://github.com/WisdomJoy/libjpeg-turbo.git repo/libjpeg
git -C repo/libjpeg checkout 0615291887

# 2. 用基准脚本重建 workspace/
python benchmark/prepare.py
```

`prepare.py` 会把 repo/ 复制到 workspace/，应用 tasks/ 里的 overlay，
并在每个工作区创建 benchmark_start 基准提交。

## 恢复 agent 补丁

```bash
for p in patches/*.agent.patch; do
  ws="workspace/opencv_arm_riscv_$(basename $p .agent.patch | sed 's/opencv_arm_riscv_//')/opencv"
  git -C "$ws" apply -3 "$p" 2>/dev/null || git -C "$ws" apply "$p"
done
# absdiff 工作区还有一处未提交的 README 标记，可选恢复
git -C workspace/opencv_arm_riscv_absdiff/opencv apply patches/opencv_arm_riscv_absdiff.uncommitted.patch
```

## 补丁内容一览

- add, convolution 各有一个 agent_solution 提交，改动都是 hal/riscv-rvv 下的少量文件
- absdiff 没有独立 agent 提交，只有一处未提交的 README 测试标记，
  overlay 的改动（flip.cpp 等）会在 prepare.py 重建时自动恢复，无需补丁

## 排除规则

`.gitignore` 已加入 `repo/` 和 `workspace/`。若要重新上传完整数据，
删掉对应条目即可。
