# 离线虚拟机实测

[回到验收结论](../../RESULTS.md) · [主机回归](../README.md) · [32 个样本](../results/guest.csv) · [每次开机与调时记录](../results/guest/)

CoreSimulator 重启后，本轮观察到的系统运行时间仍在增加。为了另测运行时间归零，实验把同一组 Linux Swift 可执行程序放入没有网卡的 QEMU 虚拟机。每次重启都会加载新内核，保留同一块独立的 ext4 磁盘。这能检验实际计时、文件和重启分支。屏幕使用时间、系统限制和回调均为测试替身。此处没有 iOS 内核、APFS、受保护文件首次解锁或手机断电的真实行为。

## 复现

可直接看下面的 JSON，不必重跑。若要复现，请在 x86_64 Linux 普通账号中先按主机说明生成自己的 ZEN_BUILD。这里用 Debian 13、一个静态 BusyBox、cpio、xz、e2fsprogs、QEMU 10.0.13、Debian cloud 内核 6.12.117。内核需内建 ext4 和 virtio PCI，另提供与内核匹配的 virtio_blk 模块。运行器使用软件模拟，无需 KVM、网络接口、挂载主机目录或管理员权限。

在仓库根目录执行。将两个文件路径替换成已经取得的本地内核和匹配模块。脚本只使用自己构建的测试二进制。prepare.sh 会把依赖复制到临时工作目录。时钟实验只修改独立虚拟机的时间。

~~~bash
export ZEN_VM="$(mktemp -d)"
export ZEN_KERNEL="/path/to/vmlinuz-6.12.117+deb13-cloud-amd64"
export ZEN_BLOCK="/path/to/virtio_blk.ko.xz"
bash validation/host/guest/prepare.sh
python3 -u -B validation/host/guest/clocks.py
python3 -u -B validation/host/guest/reboot.py --minutes 90
~~~

正式时长可选 30、60、90、120。每次另含 5 分钟和 16 分钟对照。试验按实际时间等待，每次会新建目录，保存 proof.json、串口记录及专用磁盘。init.sh 只供虚拟机用作 PID 1。不要在主机上启动这个脚本。准备程序没有联网或自动安装依赖的步骤。只有运行脚本才能新建虚拟机。

## 如何判读

- 八个相互隔离的临时会话各启动一个主进程，并分别用 SIGKILL 终止。首次关机前主动刷盘，然后直接终止虚拟机。启动后检查新的启动编号、缩短的运行时间、八份记录的摘要、允许项、模拟保护和原截止。首次刷盘使历史确定，不能据此断言正在写盘时掉电也能保留。
- 5 分钟的四个样本分别由外部驱动主结束、备用预警、备用开始，或故意不送入任何回调，等到截止超过一分钟后才触发手动路径。实际触发会额外留几秒，避免宿主与虚拟机实时时钟差导致提前调用。读操作本身不会清理规则。
- 16 分钟样本在截止前正常卸载临时卷并关闭虚拟机。截止之后开机，先观察过期状态，再注入事件。正式时长组则在临近截止时再次强制关闭并重启，核对前后是否仍受约束，再分别测试主结束、备用开始和没有执行机会的对照。测试还会故意丢弃某一组的模拟设置，确认恢复前确有空档。
- 时钟实验模拟整机自动时间请求未被系统执行。调快一小时，再送入核对事件，观察能否提前放行。另一个 5 分钟样本调慢一小时，按实际时间等待，核对能否依靠连续计时到期。此处不触碰任何手机的系统设置。

## 调慢时钟再强制重启

另有 [12 组配对对照](../results/rollback.csv)，单独统计。每个虚拟机在 5、16、60 分钟三组严格会话中使用同一时钟，分别核对三份独立的本机记录。主进程在开始后立即被终止。初始时钟预先调快 90 秒或一小时，约在开始后 150 秒把时钟调回。这样后续重新开机也会沿用调慢后的时钟。参考截止由虚拟机外的计时得到，和设备内部记录的日期分开。

先用只读方式检查，再选择同内核继续或刷盘后强制关机并启动新内核。核对磁盘摘要后送入第一次恢复事件。仍受限的样本按外部计时，在截止后约 3、18、48 秒依次送入主结束、备用预警、备用开始。仍未清理时分别在约 63、96 秒模拟点屏蔽页核对。第一次清理后停止该样本。事件由试验程序送入。改时后 iOS 会怎样调整调度，仍需真机观察。

~~~bash
for offset in 90 3600
do
  python3 -u -B validation/host/guest/combined.py --rollback "$offset"
  python3 -u -B validation/host/guest/combined.py --rollback "$offset" --reboot
done
~~~

这四轮使用不同的临时磁盘。可以只看上面的数据表。复算需要 Python 3.10 或更高版本。

## 复核现成数据

~~~bash
python3 -B validation/host/verify_guest.py validation/host/results/guest "$ZEN_VM/guest.csv"
cmp "$ZEN_VM/guest.csv" validation/host/results/guest.csv
python3 -B validation/host/verify_combined.py validation/host/results/guest "$ZEN_VM/rollback.csv"
cmp "$ZEN_VM/rollback.csv" validation/host/results/rollback.csv
~~~

单独核对现成记录时，可将 ZEN_VM 设为任意新的临时目录。验证器检查主、扩展程序的文件摘要、独立内核启动编号、磁盘内容、断网、计时、设置和手动恢复记录。主测试表里的时间列使用宿主观察时刻减原定截止，包含关机等待、启动虚拟机以及驱动程序自己引入的延迟。没有测量 iOS 调度速度。
