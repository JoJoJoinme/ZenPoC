# 在 Linux 上复核会话恢复

用 Swift 编译项目中的主程序模型、Shared 源码、ZenMonitor 与 ZenShieldAction。主程序与两个扩展入口在独立进程内运行，使用临时文件模拟跨进程服务，并用真实文件锁共享会话记录。测试代码完全位于 validation/host 中，不加入任何 iOS target。

## 快速回归

需要 Linux、Swift 6.1 或更高版本、Python 3、时区数据库。用普通用户身份从仓库根目录执行，避免超级用户越过文件访问保护。测试需要启用 Python 断言。

~~~bash
export ZEN_BUILD="$(mktemp -d)"
python3 -B validation/host/build.py "$ZEN_BUILD"
python3 -B validation/host/test_sessions.py -v
python3 -B -m unittest discover -s distribution -v
python3 -B validation/host/reboot_replay.py "$ZEN_BUILD" "$ZEN_BUILD/strict-reboot.csv"
python3 -B validation/host/parallel_callbacks.py "$ZEN_BUILD"
~~~

- 模拟授权未确定、明确拒绝、重新允许、权限请求失败和重新选择。检查撤权后旧选择不再持久化，严格保护中断后不可直接用普通模式覆盖，恢复不能延长原时段。
- 模拟登记失败、写入未生效、清除延迟、过早回调及共享文件锁超时。另在登记中途暂停主程序，让扩展回调，或直接终止进程。检查重叠规则结束后不会移除其他需要的限制。
- 验证内部版的中文到期摘要能区分系统监控、备用预警、备用开始、屏蔽页和前台操作。缺少记录、清理尚未确认或发生撤权时，不能把上一次结果归给本轮。摘要只读取现有记录，不写入设置。
- 进程中断测试让模拟设置服务在单次写入后暂停，此时进程仍持有共享文件锁。分别在启动写入的 3 个点、撤权清理的 4 个点、中途修复的 4 个点（后续到期前或到期后各一次）和到期清理的 4 个点（两种备用回调各一次）发出 SIGKILL。共 23 种组合。撤权时先只读检查本机记录里已无允许名单，再送达旧回调。测试钩子只编入主机替身。
- [并发回调测试](parallel_callbacks.py)每组同时启动六个进程，分别模拟主监控开始、结束预警、结束、备用预警、备用开始和点屏蔽页。验证设置丢失、严格规则先到期、剩余规则到期和撤权这四种状态下，竞争写入不会互相覆盖。各时长重复三次，每次运行共 72 组。故意乱序送达不代表 iOS 会以这种方式调用扩展。
- 重启样本通过注入日期和开机时长计算，包含新开机时长追上旧值的情况。时间边界测试覆盖四个时区、闰日、年界、夏令时转换及反复校时。时区比较的是 UTC 日期分量。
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

## 证据边界

测试使用字符串代替 Apple 的匿名标识。回调由测试程序在指定时刻主动送达。检查步骤只读文件，不会触发恢复。每行的 relativeToOriginalEnd 是观察时刻相对原截止的秒数，包含进程启动和读取时间。它不能用于估算 iOS 调度延迟。这里没有 iPhone 身份认证、系统服务实际执行、真实重启或签名验证。对应的 [iPhone 真机验收](../../distribution/device-tests.md) 单独进行。
