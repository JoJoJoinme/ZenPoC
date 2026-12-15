# 在 Linux 上复核会话恢复

用 Swift 编译项目中的主程序模型、Shared 源码、ZenMonitor 与 ZenShieldAction。主程序与两个扩展入口在独立进程内运行，使用临时文件模拟跨进程服务，并用真实文件锁共享会话记录。测试代码完全位于 validation/host 中，不加入任何 iOS target。

[本轮结果](../RESULTS.md) · [各构建检查数与源码校验值](results/summary.json) · [按时长和恢复来源核对](results/timing.csv) · [独立虚拟机的断网与重启](guest/README.md)

## 快速回归

需要 Linux、Swift 6.1 或更高版本、Python 3、时区数据库。用普通用户身份从仓库根目录执行，避免超级用户越过文件访问保护。测试需要启用 Python 断言。

~~~bash
export ZEN_BUILD="$(mktemp -d)"
python3 -B validation/host/build.py "$ZEN_BUILD"
python3 -B validation/host/test_sessions.py -v
python3 -B validation/host/model_checks.py "$ZEN_BUILD" "$ZEN_BUILD/model.csv"
python3 -B -m unittest discover -s distribution -v
python3 -B validation/host/reboot_replay.py "$ZEN_BUILD" "$ZEN_BUILD/strict-reboot.csv"
python3 -B validation/host/reboot_replay.py "$ZEN_BUILD" "$ZEN_BUILD/hard-reboot.csv" --hard
python3 -B validation/host/parallel_callbacks.py "$ZEN_BUILD"
~~~

- Hard 专注用独立标记区分空例外列表和无效的旧选择。测试网站类别屏蔽与内容过滤的读回、写入失败回退、与自选模式切换、撤权、恢复和到期清除。仅运行这组用例可执行 `python3 -B validation/host/test_sessions.py HardFocusTests -v`。这些替身不能验证 Safari 实际能否加载网页。
- 模拟授权未确定、明确拒绝、重新允许、权限请求失败和重新选择。检查撤权后旧选择不再持久化，严格保护中断后不可直接用普通模式覆盖，恢复不能延长原时段。
- 模拟登记失败、写入未生效、清除延迟、过早回调及共享文件锁超时。另在登记中途暂停主程序，让扩展回调，或直接终止进程。检查重叠规则结束后不会移除其他需要的限制。
- 验证内部版的中文到期摘要能区分系统监控、备用预警、备用开始、屏蔽页和前台操作。缺少记录、清理尚未确认或发生撤权时，不能把上一次结果归给本轮。摘要只读取现有记录，不写入设置。
- 进程中断测试让模拟设置服务在单次写入后暂停，此时进程仍持有共享文件锁。分别在启动写入的 3 个点、撤权清理的 4 个点、中途修复的 4 个点（后续到期前或到期后各一次）和到期清理的 4 个点（两种备用回调各一次）发出 SIGKILL。共 23 种组合。撤权时先只读检查本机记录里已无允许名单，再送达旧回调。测试钩子只编入主机替身。
- [并发回调测试](parallel_callbacks.py)每组同时启动六个进程，分别模拟主监控开始、结束预警、结束、备用预警、备用开始和点屏蔽页。验证设置丢失、严格规则先到期、剩余规则到期和撤权这四种状态下，竞争写入不会互相覆盖。各时长重复三次，每次运行共 72 组。故意乱序送达不代表 iOS 会以这种方式调用扩展。
- 重启样本通过注入日期和开机时长计算，包含新开机时长追上旧值的情况。时间边界测试覆盖十二个时区、闰日、年界、夏令时转换及反复校时。每个时区还核对 468 个年界窗口。跨 UTC 年份的窗口用同一个固定时区表示两个端点，转换回来必须是原定时刻。
- [重启与设置丢失](reboot_replay.py)在每个独立环境先建立严格会话并终止主进程，改写临时记录的时钟读数，保留两个监控登记。组合 6 种时长、2 种开机时长关系、4 种模拟存储状态和 8 个时间点，包含两次备用核对正常送达和延迟 15 秒送达。每一行先只读核对，再向扩展送达表中列出的回调。未到期时检查原截止、允许项及三项设置，再将输入推进到过期并复查清理。已过期时直接验证清理。测试程序不会更改主机日期、时区或系统设置。[本轮 384 组结果](results/strict-reboot.csv)

## 实际计时

以下每条命令分别运行对应时长，再等待约一分钟。输出保存在临时构建目录中。

~~~bash
python3 -B validation/host/strict_replay.py "$ZEN_BUILD" "$ZEN_BUILD/strict-5m.json" 300
python3 -B validation/host/strict_replay.py "$ZEN_BUILD" "$ZEN_BUILD/strict-16m.json" 960
~~~

严格保护每种时长创建七个独立环境，登记后对每个主进程发出 SIGKILL。覆盖主回调、截止后 15 秒仅收到备用预警、截止后 45 秒仅收到备用开始、模拟重启、撤权后重新选择、无回调直到点屏蔽页、撤权后一直未恢复。主监控结束预警早到时也会检查是否提前解除。模拟首次解锁前文件不可读的步骤依赖非 root 用户，并在尝试后立即恢复临时文件的权限。模拟重启时同时更新旧开机时长的起点和最近一次读数。执行中的记录写入临时 .partial 文件，全部检查通过后才转为正式 JSON。

普通模式另有五个独立环境，包含重新打开时权限暂未确定、前台恢复等对照。

~~~bash
python3 -B validation/host/timed_replay.py "$ZEN_BUILD" "$ZEN_BUILD/5m.json" 300
python3 -B validation/host/timed_replay.py "$ZEN_BUILD" "$ZEN_BUILD/16m.json" 960
~~~

### 核对完整时长记录

在两个构建上分别把上面的秒数换成 300、960、1800、3600、5400、7200。文件名以 debug 或 release 开头，对应 Swift 主机调试编译与优化编译，再接 strict 或 timed 和分钟数，例如 `debug-strict-5.json`。每个文件保留独立的进程观察记录。24 个文件全部完成后执行下列命令，需要 Python 断言开启。

~~~bash
python3 -B validation/host/verify_timing.py "$ZEN_BUILD/timing" "$ZEN_BUILD/timing.csv"
~~~

核对脚本独立检查每例的截止、到期前后状态和清理来源，特别要求无回调对照如实保留仍被屏蔽的结果。对照符合预期并不代表设备通过自动恢复目标。

## 证据边界

测试使用字符串代替 Apple 的匿名标识。回调由测试程序在指定时刻主动送达。检查步骤只读文件，不会触发恢复。每行的 relativeToOriginalEnd 是观察时刻相对原截止的秒数，包含进程启动和读取时间。它不能用于估算 iOS 调度延迟。主机上的重启回放只移动时钟输入。另有[离线虚拟机](guest/README.md)实际重启 Linux 内核。两者都没有 iPhone 身份认证、移动设备系统服务强制执行或分发签名。对应的 [iPhone 真机验收](../../distribution/device-tests.md) 单独进行。

## 开始会话、重叠规则和旧记录升级

在上面的主机构建完成后执行。升级测试还需要本地 Git 历史中的三个旧版本。只在临时目录解包，不切换当前分支。

~~~bash
python3 -B validation/host/admission_replay.py "$ZEN_BUILD" "$ZEN_BUILD/admission.csv"
python3 -B validation/host/overlap_replay.py "$ZEN_BUILD" "$ZEN_BUILD/overlap.csv"
previous="$(mktemp -d)"
for commit in 96e02ef 8b69a9a f5621fb
do
  mkdir -p "$previous/$commit-src"
  git archive "$commit" | tar -x -C "$previous/$commit-src"
  python3 -B "$previous/$commit-src/validation/host/build.py" "$previous/$commit"
done
python3 -B validation/host/upgrade_replay.py "$previous" "$ZEN_BUILD" "$ZEN_BUILD/migrations.csv"
~~~

- [开始会话时中断](admission_replay.py)让主登记或备用登记暂停，在此期间触发回调、撤权、旧规则到期、新规则到期、登记超时和授权暂未确定。六种时长、普通和严格保护、不同已有规则状态共 [408 组](results/admission.csv)。逐次核对是否应该允许开始、名单和整机保护。
- [重叠规则](overlap_replay.py)穷举 1 至 8 条规则的 510 种普通与严格组合。每条规则排除不同的允许项，按固定种子打乱到期顺序。每一步用独立计算的名单交集和严格状态核对 Swift 结果，确认拒绝冲突或超限的新增规则时保留原规则。该实验直接调用引擎，正式界面没有叠加入口。[510 组结果](results/overlap.csv)
- [升级测试](upgrade_replay.py)先运行旧版主程序，写入会话后终止进程。保持测试目录不变，用新版程序和扩展执行。覆盖六种时长、旧的普通与严格记录、权限未确定、撤权、丢失登记和到期。中断后继续只能使用新选择和原截止。每个新构建 156 例。这里检验跨版本文件兼容，模拟器内的安装覆盖另有测试。[156 组结果](results/migrations.csv)

## 让进程无法新建网络连接

[离线测试启动器](offline.py)只给当前 Linux 测试进程和它的子进程安装 seccomp 规则，拒绝新建套接字。运行前后分别检查 IPv4、IPv6 的 TCP、UDP，另启动独立子进程核对继承关系。无需管理员权限，不会修改系统防火墙。主机需提供 libseccomp。规则无法启用时直接报错，不能当作离线测过。

~~~bash
python3 -B validation/host/offline.py check
python3 -B validation/host/offline.py sessions
python3 -B validation/host/offline.py reboot "$ZEN_BUILD" "$ZEN_BUILD/offline-reboot.csv"
python3 -B validation/host/offline.py strict "$ZEN_BUILD" "$ZEN_BUILD/offline-strict-5.json" 300
python3 -B validation/host/offline.py timed "$ZEN_BUILD" "$ZEN_BUILD/offline-timed-5.json" 300
~~~

一次跑完所有 5、16、30、60、90、120 分钟实等对照，请提前准备普通和优化的两个构建目录。完整实验同时启动 24 个驱动程序，最长一组大约 121 分钟。输出目录须是新路径。

~~~bash
output="$(mktemp -d)"
python3 -B validation/host/offline_batch.py /path/to/debug /path/to/release "$output/offline"
~~~

[离线计时表](results/offline.csv)与[普通计时表](results/timing.csv)各列 144 个同条件的主机会话，两个批次使用相同的 Swift 可执行程序。重启项仍是替换时钟读数，不会重启电脑。每个进程的[退出码、计时、摘要](results/offline/batch.json)和[断网检查记录](results/offline-logs/)均保留。脚本进入测试前、独立子进程中和结束后都要核对不能新建网络连接。不能拿这些结果估算 iPhone 离线成功率。

第一次仅选 5、16、90 分钟时，12 个计时子任务退出码均为 0，全部记录能单独复算，但外层命令退出码为 1，原因未确定。为避免将外层失败列为通过，另用上述批量程序重新执行 6 种时长，按每个任务的退出码核对。早先 72 组只作对照，不计入总数。

## 同一个 App 进程内的权限反转与任务取消

[19 组对照](results/model.csv)使用业务代码中的 SessionModel 与 SessionClient。授权、应用令牌、监控和设置由 Linux 测试代码提供。在启动一次操作后跟踪同一个模型，不会在两次事件之间另起主程序来重置标记。最后用独立进程核对记录和到期处理。

- 8 组在启动时丢失主或备登记，等登记尝试真正发生后取消 Swift 任务。拒绝同时清除历史和开始第二次专注。新规则没有落地，既有规则及原定截止保留。
- 8 组在后台修复缺失的主、备登记时打断任务。一半同时模拟撤权后又授权。已观察到撤权的严格保护必须中断，旧选择必须消失。重新确认后只能继续到原定截止。
- 2 组让一次拒绝与再次批准连续到达，下一次读取才做核对。1 组核对文件错误分类、权限请求失败后的提示、来源不明和被截断的日志。这些日志不能算自动恢复证据。

普通、优化、地址检查、线程检查和覆盖率构建分别生成同一份结果。这里实际取消的是 Swift 任务。进程杀死和内核重启在其他试验中独立验证。

## 谁先发现设置丢失

主程序被终止后，清除临时环境中的三项模拟设置，保留会话文件和两项登记。每种时长和模式分别试四种顺序。两个构建各跑 48 组，输出一致。[分项记录](results/access-order.csv)

~~~bash
python3 -B validation/host/access_order.py "$ZEN_BUILD" "$ZEN_BUILD/access-order.csv"
~~~

1. 主程序先收到拒绝。旧名单清空，屏蔽页随后核对也不会重新启用。
2. 监控先处理。主程序还没有收到拒绝，监控会根据现有记录修复请求。主程序收到拒绝后撤销请求并移除旧名单。
3. 屏蔽页先处理。观察到与监控先处理相同的顺序。
4. 只收到允许，从未观察到拒绝。程序把状态当作仍然有效的原会话，修复旧请求。

这里没有模拟 Apple 令牌作废，更没有实测撤权后系统是否继续调起扩展。第 4 组仅构造和设置丢失相同的输入。若机主在 Zen 关闭期间撤权又恢复，须在真机核对程序能看到哪些信号。见[真机验收](../../distribution/device-tests.md)。

## 在文件写入期间暂停进程

[逐次计时](results/suspension.csv) · [原始检查点和回调错误](results/suspension.json)

这组对照另用 16 个独立的 5 分钟会话。用例和正式程序的区别在于替身写入模拟屏蔽后，可以在返回时暂停。发送 SIGSTOP 时，生产代码还没有释放进程间的文件锁。测试进程只对自己启动的子进程发送信号。另一组在提交后暂停，检查锁是否已经释放。两种编译、两种模式、四种暂停条件各一遍。程序逐次检查实际锁状态、截止前两秒的策略、截止后一分钟的策略以及最终状态。

| 挂起点与终止时间 | 主结束 | 备用预警 | 备用开始 | 截止后 60 秒 |
| --- | --- | --- | --- | --- |
| 提交后，未持锁 | 已清理 | 再次核对 | 再次核对 | 已解除 |
| 持锁，截止后 10 秒终止 | 超时 | 已清理 | 再次核对 | 已解除 |
| 持锁，截止后 30 秒终止 | 超时 | 超时 | 已清理 | 已解除 |
| 持锁，截止后 65 秒终止 | 超时 | 超时 | 超时 | 尚未解除 |

最后四个样本在第 65 秒终止了持锁进程。单纯释放文件锁不会触发清理。只读观察仍为受限，之后走屏蔽页核对路径才解除。该结果说明即使三次回调都到达，仍可能因写入互斥而超时。无法用这组实验判断 iOS 会不会让进程在同一点暂停或持续暂停多久。不能把它计作真实低电量模式或锁屏试验。

使用下一节的构建方法准备两个独立目录，分别放普通和优化的可执行程序。下例大约运行 6 分钟，默认并行 16 组。请将两个目录换成自己的路径。

~~~bash
output="$(mktemp -d)"
python3 -B validation/host/suspend_replay.py /path/to/debug /path/to/release "$output"
~~~

## 如果第一分钟没有任何机会执行

[逐组结果](results/late.csv) · [逐次观察和事件来源](results/late.json) · [复现脚本](late_replay.py)

主程序建立会话后立即被终止。5、16、90 分钟三种时长，分别运行普通与严格模式、调试与优化构建。每种组合有三条独立路径，共 36 组。每组都跳过主结束、备用开始预警和备用开始。用只读进程检查截止后 60 秒的状态，并核对会话文件的摘要，确保只读检查没有唤起恢复。

| 送入的唯一事件 | 相对原截止 | 验证的行为 |
| --- | --- | --- |
| 备用窗口的结束预警 | 晚 16 分 15 秒 | 只收到很晚的预警时能否清理 |
| 备用窗口的结束 | 晚 16 分 45 秒 | 只收到很晚的结束回调时能否清理 |
| 点屏蔽页核对 | 晚 16 分 50 秒 | 备用窗口结束后 1 秒仍无事件，手动操作能否恢复 |

以上时间由备用窗口在截止后 45 秒开始、持续 16 分钟、提前 30 秒发出结束预警推算。事件由测试进程送入。三条路径都超过一分钟，即使最终清理成功，也不能作为按时自动恢复的证据。

最长一组约需 107 分钟。选择新路径以免覆盖早先的记录。

~~~bash
output="$(mktemp -d)"
python3 -B validation/host/late_replay.py /path/to/debug /path/to/release "$output/late"
~~~

## 重建带额外检查的版本

使用支持相应工具的 Swift 工具链。下面以普通的严格并发编译为例，优化构建在 swiftc 之后加 -O。每次使用空目录，运行一次快速回归。不要将本节的编译器包装脚本用于签名包。

~~~bash
export ZEN_BUILD="$(mktemp -d)"
cat > "$ZEN_BUILD/compiler" <<'SH'
#!/bin/sh
exec swiftc -strict-concurrency=complete -warnings-as-errors "$@"
SH
chmod u+x "$ZEN_BUILD/compiler"
python3 -B validation/host/build.py "$ZEN_BUILD" --swiftc "$ZEN_BUILD/compiler"
python3 -B validation/host/test_sessions.py -v
python3 -B validation/host/parallel_callbacks.py "$ZEN_BUILD"
~~~

- 地址检查用 `-sanitize=address -gline-tables-only`，设置 `ASAN_OPTIONS=halt_on_error=1`。线程检查另建目录用 `-sanitize=thread -gline-tables-only`，设置 `TSAN_OPTIONS=halt_on_error=1`。两者分开编译和运行。
- 覆盖率另行编译，加 `-profile-generate -profile-coverage-mapping -gline-tables-only`。编译和执行前设置 `export LLVM_PROFILE_FILE="$ZEN_BUILD/zen-%m.profraw"`。基础回归合并主程序、扩展、时钟与日期样本四个可执行文件。扩展回归再跑 model_checks 和 admission_replay，加入第五个可执行文件 model-probe，排除测试代码和 Swift 运行库。这里只统计能在 Linux 编译的八个产品源文件。
- 要校验仓库中的现成记录，可直接使用 `python3 -B validation/verify_results.py --current`。无需等完整计时，也不会发起 Apple 请求。

~~~bash
python3 -B validation/host/model_checks.py "$ZEN_BUILD" "$ZEN_BUILD/model.csv"
python3 -B validation/host/admission_replay.py "$ZEN_BUILD" "$ZEN_BUILD/admission.csv"
llvm-profdata merge -sparse "$ZEN_BUILD"/*.profraw -o "$ZEN_BUILD/zen.profdata"
llvm-cov report "$ZEN_BUILD/host" -object "$ZEN_BUILD/extension" -object "$ZEN_BUILD/grid" -object "$ZEN_BUILD/boundaries" -object "$ZEN_BUILD/model-probe" -instr-profile="$ZEN_BUILD/zen.profdata" -ignore-filename-regex='(validation/|swift/usr/lib)'
~~~
