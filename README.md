# ZenPoC

这个 iPhone 实验使用 Apple 的 FamilyControls、ManagedSettings 和 DeviceActivity，在用户主动开始后限制白名单以外的 App。验收构建默认时长为 5 分钟，另有 16 分钟对照。

公开仓库包含原生工程及 Xcode 27 无签名检查。GitHub Actions 手动任务提供两项检查。归档检查验证主程序和三个扩展的 arm64 iOS 构建产物，模拟器检查在 iOS 27 的 iPhone 16 Pro 模拟器上编译、安装并启动主程序。

真机上的屏幕使用时间授权、重启后的屏蔽以及到期自动放行，需要带有相应权限的签名构建和实际设备。
