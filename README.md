# ZenPoC

[只有 iPhone 时怎么安装与申请权限](distribution/iphone.md) · [下载手机说明 PDF](distribution/Zen-iPhone-Guide.pdf) · [打开 TestFlight 构建入口](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)

这个 iPhone 实验使用 Apple 的 FamilyControls、ManagedSettings 和 DeviceActivity，在用户主动开始后限制白名单以外的 App。验收构建默认时长为 5 分钟，另有 16 分钟对照。

GitHub Actions 的归档检查验证主程序和三个扩展的 arm64 iOS 构建产物。模拟器检查在 iOS 27 的 iPhone 16 Pro 模拟器上编译、安装并启动主程序。独立的 TestFlight 入口可先手动运行发布预检，再由持有 Apple 授权的仓库所有者发起内部测试上传。

Apple 对个人授权的说明明确列出系统设置中的撤权入口，个人授权也不会自动禁止删除 App。正在进行的会话能否扛过划掉主程序、离线重启，以及到期能否自行恢复，仍需要签名构建和真机实测。[Apple 对个人授权的说明](https://developer.apple.com/videos/play/wwdc2022/110336/)

Xcode 27.1 已成功归档主程序和三个扩展。在 iPhone 16 Pro / iOS 27.2 模拟器上，App 已启动，Apple DeviceActivity 返回了 5 分钟和 16 分钟试验预期的主窗口与恢复窗口。[原生构建及区间计算记录](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46284876182)

手动运行 authorization 或更新 ci/authorization 测试分支可在一次性模拟器尝试个人授权，保存 API 返回值与屏幕截图。该测试使用临时入口并保持分发工程独立。

模拟器上的两轮授权实验记录了系统的首次提示，以及点击 Continue 后的「Allow with Passcode」页面。系统仍在等待身份验证，本轮尚未开始会话。[授权结果与截图](validation/apple/results/consent/README.md)
