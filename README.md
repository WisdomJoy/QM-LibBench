# QM-LibBench

QM-LibBench 用于验证跨架构的算子迁移。给 Agent 提供源架构实现和任务说明，让它生成目标架构代码，再检查结果是否正确、运行速度是否达到要求。

目前包含 OpenCV、ncnn 和 libjpeg 的任务。目标架构按任务区分，涉及 ARM、RISC-V 和 LoongArch。项目仍在完善中，Agent 接口和板端测试尚未接通。

## 当前能力

`entrypoint.sh` 下载库源码。`benchmark/run.py` 准备任务工作区并导出 patch，但调用的仍是 `fake_agent()`，只向 `target_file` 写入两行注释，还不会使用 `prompt.txt` 生成算子实现。直接运行它只能检查流程，不能得到有效的迁移结果。

`benchmark/evaluate.py` 重新准备工作区、应用 patch、调用 Docker 编译，并收集可执行文件。结果中的 `passed` 和 `score = 1` 只表示容器返回成功，不能据此判断算子正确或性能达标。脚本也不会因收集到的可执行文件不齐全而自动判定失败。

正确性和性能测试目前需要手动在对应架构的板子上完成。

## 目录

| 路径 | 用途 |
| --- | --- |
| `tasks/` | 每个算子的任务说明、元数据和 overlay |
| `benchmark/` | 任务加载、工作区准备、补丁生成和编译评估 |
| `entrypoint.sh` | 下载基础源码 |
| `Dockerfile` | 构建交叉编译环境 |
| `repo/` | 下载后的基础源码 |
| `workspace/` | 每个任务的独立源码副本 |
| `predictions/` | 每个任务生成的 patch |
| `bins/` | 编译后收集的可执行文件 |
| `results/` | 编译日志和汇总结果 |
| `draft/` | 临时脚本、复验记录和备份材料 |
| [DEVICE_ACCESS_STATUS.md](DEVICE_ACCESS_STATUS.md) | 测试设备和远程文件使用边界 |

正式任务主要放在 `tasks/<repo>/<target_arch>/<operator>/`。每个任务包含 `prompt.txt`、`metadata.json` 和 `overlay/`。任务 ID 采用 `<repo>_<source_arch>_<target_arch>_<operator>`。

`tasks/ncnn3/` 和 `tasks/opencv3/` 是作者用于测试的目录。批量运行时务必加上 `--repo opencv,ncnn,libjpeg`。

## 准备环境

宿主机需要 Git、Python 3.10 或更新版本，以及可正常使用的 Docker。下载源码和构建镜像都需要联网，并需要预留源码副本及编译产物的磁盘空间。

下面命令从本仓库根目录执行。作者原说明中的 `qml-bench` 是仓库目录名，在本机对应 `/home/yongjie/Repo/QM-LibBench`。

```bash
cd /home/yongjie/Repo/QM-LibBench
bash entrypoint.sh
docker build -t qml-bench .
```

源码下载到 `repo/`。OpenCV 默认固定到脚本中的 commit，ncnn 和 libjpeg 从脚本指定的仓库克隆。已有库目录会跳过下载，不会自动更新或切换版本。正式实验应记录三个库的实际 commit，保证生成补丁和评估时使用同一份源码。

后续 Python 命令都要在 `benchmark/` 内执行，脚本使用相对当前目录的路径。

## 准备工作区

先查看正式任务，再准备工作区。

```bash
cd benchmark
python replace.py --list --repo opencv,ncnn,libjpeg
python replace.py --repo opencv,ncnn,libjpeg
```

也可先选择一个任务准备工作区。

```bash
python replace.py --repo opencv --task opencv_arm_riscv_absdiff
```

准备阶段会把 `repo/<repo>/` 复制到 `workspace/<task_id>/<repo>/`，再应用 overlay。若同名工作区已存在，会先删除重建，运行前应保存其中需要保留的修改。

overlay 必须完整替换指定目标路径。先移除原目标目录中的内容，再放入 overlay，确保该算子的官方目标架构实现已被移除。只把文件合并进去会留下旧实现，影响迁移实验。

当前替换位置由 `benchmark/repo_config.py` 定义。

| 库 | overlay 来源 | 工作区内的替换目标 |
| --- | --- | --- |
| OpenCV | `overlay/riscv-rvv/` | `hal/riscv-rvv/` |
| ncnn | `overlay/<target_arch>/` | `src/layer/<target_arch>/` |
| libjpeg | `overlay/rvv/` | `simd/rvv/` |
| libjpeg | `overlay/jsimd.c` | `simd/jsimd.c` |
| libjpeg | `overlay/jsimd.h` | `simd/jsimd.h` |

替换完成后创建 Git 基准提交。之后外部 Agent 或开发者可在工作区中编写目标架构代码。

## 编译评估

在工作区中完成代码修改后，从 `benchmark/` 执行评估。

```bash
python evaluate.py --repo opencv,ncnn,libjpeg
```

单任务调试时可保留工作区。

```bash
python evaluate.py --repo opencv --task opencv_arm_riscv_absdiff --keep-workspace
```

评估会检查工作区相对于基准提交的代码修改。若无改动则跳过容器编译并输出提示；若有改动则导出补丁到 `predictions/<task_id>.patch` 并启动 `qml-bench` 容器进行编译。单个容器执行的超时为 300 秒。

编译日志和状态默认写入 `results/evaluation_results.json`，可执行文件写入 `bins/<task_id>/`。未指定 `--keep-workspace` 时，评估结束后会删除该任务工作区。

开始实际评估前，脚本会清空整个 `bins/`，即使只评估一个任务也会如此。默认结果文件也会被覆盖。需要保留的产物和日志应先备份到 `draft/` 中独立的实验目录。

## 板端测试

根据任务的 `target_arch` 选择设备，访问方式和安全边界以 [DEVICE_ACCESS_STATUS.md](DEVICE_ACCESS_STATUS.md) 为准。所有远程文件必须放在 `~/yongjie/aris-runs/<run-id>/` 下。

将 `bins/<task_id>/` 中的程序及所需动态库、测试数据上传到本次实验目录。先核对可执行文件架构、板端运行库及向量指令支持，再运行 `metadata.json` 中的 `correctness_test_commands` 和 `performance_test_commands`。命令中的 `./` 相对板端当前目录，测试前需要核对文件位置。

正确性测试通过后再比较性能。性能比较应在同一块板子上使用一致的构建参数、输入、线程数和运行条件，并记录比较基准及多次运行结果。模拟环境可用于补充功能检查，真实性能结论需要来自目标设备。

每次实验应保留任务 ID、源码 commit、patch、编译参数、设备信息、完整日志、退出码及测试结果，并回收至本地。编译通过、正确性通过和性能结果要分开记录。

## 后续完善

接入真实 Agent，使其读取任务说明并生成实现。补齐远程设备调度、产物上传、测试执行和结果回收。模拟执行与远程板端测试仍是待完善的方向，当前代码没有提供自动切换能力。

`metadata.json` 的路径和测试命令需要结合对应版本的源码持续核对。已补齐正式 OpenCV 任务的 `target_file`，修正实验 convolution 的目标目录，并调整 sub 和 blur 的测试命令。部分新建目标文件采用算子名命名，Agent 仍需实现任务要求的完整接口。

ncnn 的 `target_file` 仍使用 `1.cpp`，libjpeg 使用 `1.c`。这些占位文件能否被定制版本的构建脚本收集，需在下载基准库后确认。ncnn 通常按 `<算子>_<架构>.cpp` 选择实现，不能把占位文件生成成功视为算子已接入。

实验目录中的 metadata 使用正式库名，会与正式任务生成相同的内部任务 ID，存在工作区和补丁覆盖问题。当前应只选择正式三库，后续需要在加载逻辑中分开处理任务集名称和源码库名称。

静态检查可以发现配置错误，最终可运行性仍需通过编译和板端测试确认。
