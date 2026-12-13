# 在 Linux 上复核会话恢复

用 Swift 编译项目中的主程序模型、Shared 源码、ZenMonitor 与 ZenShieldAction。主程序和两个扩展入口在独立进程内运行，使用临时文件模拟跨进程服务，并用真实文件锁共享会话记录。测试代码完全位于 validation/host 中，不加入任何 iOS target。

需要 Linux、Swift 6.1 或更高版本、Python 3、时区数据库。从仓库根目录执行以下命令。

~~~bash
export ZEN_BUILD="$(mktemp -d)"
python3 -B validation/host/build.py "$ZEN_BUILD"
python3 -B validation/host/test_sessions.py -v
python3 -B -m unittest discover -s distribution -v
~~~

用以下命令分别跑实际计时的短时组与对照组。每次实验在所选时长之后还要等约 61 秒。输出保存在临时构建目录中。

~~~bash
python3 -B validation/host/timed_replay.py "$ZEN_BUILD" "$ZEN_BUILD/5m.json" 300
python3 -B validation/host/timed_replay.py "$ZEN_BUILD" "$ZEN_BUILD/16m.json" 960
~~~

## 验证范围

- 测试替身要求在主执行器上读取授权状态。通过验证未知、明确拒绝和成功恢复三个分支，区分冷启动与撤权。
- 模拟登记失败、仅主监控或仅备用监控丢失、写入未生效、清除延迟、过早回调及共享文件锁超时。另在登记中途暂停主程序，让扩展回调，或直接终止进程。
- 重启样本通过注入日期和本次开机时长计算，包括新开机时长追上旧值的情况。时间边界测试覆盖四个时区、闰日、年界、夏令时转换及反复校时。时区比较的是 UTC 日期分量。受控测试不更改宿主机的日期或时区设置。
- 实际计时实验创建五个独立会话环境。登记后对每个主进程发出 SIGKILL。回调由测试程序在指定时刻主动送达，另设无人调用、屏蔽页恢复及前台恢复的对照组。检查步骤只读文件，不会触发恢复。
- 构建使用字符串代替 Apple 的匿名标识。测试不包含 iOS 用户身份认证、系统服务实际执行、设备重启、系统调度可靠性或签名验证。对应的 [iPhone 真机验收](../../distribution/device-tests.md) 单独进行。
