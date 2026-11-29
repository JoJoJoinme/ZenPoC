# ZenPoC

这个 iPhone 实验使用 Apple 的 FamilyControls、ManagedSettings 和 DeviceActivity，在用户主动开始后限制白名单以外的 App。验收构建默认时长为 5 分钟，另有 16 分钟对照。

公开仓库包含原生工程及 Xcode 27 无签名检查。GitHub Actions 手动任务提供两项检查。归档检查验证主程序和三个扩展的 arm64 iOS 构建产物，模拟器检查在 iOS 27 的 iPhone 16 Pro 模拟器上编译、安装并启动主程序。

真机上的屏幕使用时间授权、重启后的屏蔽以及到期自动放行，需要带有相应权限的签名构建和实际设备。

Xcode 27.1 已成功归档主程序和三个扩展。在 iPhone 16 Pro / iOS 27.2 模拟器上，App 已启动，Apple DeviceActivity 返回了 5 分钟和 16 分钟试验预期的主窗口与恢复窗口。[原生构建及区间计算记录](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46284876182)

手动运行 authorization 或更新 ci/authorization 测试分支可在一次性模拟器尝试个人授权，保存 API 返回值与屏幕截图。该测试使用临时入口并保持分发工程独立。

模拟器上的两轮授权实验记录了系统的首次提示，以及点击 Continue 后的「Allow with Passcode」页面。系统仍在等待身份验证，本轮尚未开始会话。[授权结果与截图](validation/apple/results/consent/README.md)
