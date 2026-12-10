# ZenPoC

[只有 iPhone 时怎么安装与申请权限](distribution/iphone.md) · [下载手机说明 PDF](distribution/Zen-iPhone-Guide.pdf) · [打开 TestFlight 构建入口](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)

这个 iPhone 实验使用 Apple 的 FamilyControls、ManagedSettings 和 DeviceActivity，在用户主动开始后限制白名单以外的 App。验收构建默认时长为 5 分钟，另有 16 分钟对照。

GitHub Actions 的归档检查验证主程序和三个扩展的 arm64 iOS 构建产物。模拟器检查在 iOS 27 的 iPhone 16 Pro 模拟器上编译、安装并启动主程序。独立的 TestFlight 入口可先手动运行发布预检，再由持有 Apple 授权的仓库所有者发起内部测试上传。

Apple 对个人授权的说明明确列出系统设置中的撤权入口，个人授权也不会自动禁止删除 App。正在进行的会话能否扛过划掉主程序、离线重启，以及到期能否自行恢复，仍需要签名构建和真机实测。[Apple 对个人授权的说明](https://developer.apple.com/videos/play/wwdc2022/110336/)

Xcode 27.1 已成功归档主程序和三个扩展。在 iPhone 16 Pro / iOS 27.2 模拟器上，App 已启动，Apple DeviceActivity 返回了 5 分钟和 16 分钟试验预期的主窗口与恢复窗口。[原生构建及区间计算记录](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46284876182)

TestFlight 发布预检已在 GitHub 的 Mac 上通过。Xcode 生成了 iPhone 真机架构的归档，脚本读回了四个组件请求的权限，并检查了内部 TestFlight 导出选项和上传工具的认证参数。这次使用本地归档签章，Apple 分发签名和上传仍待团队授权。[发布预检的 Xcode 步骤](https://github.com/JoJoJoinme/ZenPoC/actions/runs/48602906333/job/149353936753#step:3:1)

手动运行 authorization 或更新 ci/authorization 测试分支可在一次性模拟器尝试个人授权，保存 API 返回值与屏幕截图。该测试使用临时入口并保持分发工程独立。

模拟器上最近一次取得的系统画面是点击 Continue 后的「Allow with Passcode」，当时的授权状态为 Not Determined。12 月 11 日的两次重测分别停在界面测试启动和模拟器安装阶段，均未取得授权结果或启动会话。[授权结果、截图与重测记录](validation/apple/results/consent/README.md)
