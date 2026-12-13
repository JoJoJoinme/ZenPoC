# Zen 专注

一款在自己的 iPhone 上使用的定时专注工具。选择需要保留的 App，确认时长后开始。Zen 内不提供提前结束按钮。系统负责实施限制，到期后可通过系统回调、屏蔽页和主程序恢复。

[只用 iPhone 安装](distribution/iphone.md) · [下载手机指南](distribution/Zen-iPhone-Guide.pdf) · [申请分发权限](distribution/family-controls-request.txt) · [打开 GitHub 构建入口](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)

## 怎么选择构建

| 操作 | 产物 | 用途 |
| --- | --- | --- |
| check | ZenApp / Release 和 ZenAcceptance / Acceptance 的无 Apple 身份归档 | 无需密钥，核对两个版本、四个组件、权限声明和发布工具 |
| upload | 内部 TestFlight 专用构建，5、16 分钟 | 在自己手机上验证短时会话和恢复 |
| upload-release | 正式候选构建，30、60、90、120 分钟 | 同一构建先在 TestFlight 验收，再由本人决定是否提交 App Review |

仅仓库所有者从 master 手动选择上传操作时才会使用 testflight 环境的 Apple 配置。签名要求有效会员、四个显式 App ID 的 Family Controls 分发批准、正确的 App Group、App Store Connect 项目和可用的签名权限。公开的源码、无签名归档和模拟器截图不能安装到 iPhone。

[商店描述、审核备注与合规清单](distribution/app-store.md) · [两种尺寸的截图](distribution/screenshots/README.md) · [真机验收方法](distribution/device-tests.md) · [下载验收表](distribution/Zen-Device-Checks.xlsx) · [隐私政策](PRIVACY.md) · [支持](SUPPORT.md)

## 能力与限制

- 标准个人授权，系统选择器保留 1 到 50 个具体 App。无分类白名单、独立网站过滤或设备管理描述文件。电话、信息、地图等需按设备逐项验证。
- 用户可以在系统设置撤回授权或删除 App。再次授权时请重新选择。Zen 不能保证防卸载、防撤权、强制重启后持续限制或精确到秒地自动放行。[Apple 个人授权说明](https://developer.apple.com/videos/play/wwdc2022/110336/)
- 采用原定截止和连续计时中较早的到期结果。调快系统时间可能提前放行。锁屏、重启、用户何时重新使用设备以及系统调度都会影响实际恢复时机。
- 测试结束时，先开受限 App。若需点「核对结束时间」或重开 Zen 才恢复，请单独记录。仍无法恢复时按[支持页](SUPPORT.md)操作。

## 验证范围

[查看 12 月 13 日的修复与验证记录](validation/RESULTS.md) · [手机下载验收报告](distribution/Zen-Verification.pdf)

[主机回归与计时复现](validation/host/README.md) 用 Linux Swift 和独立进程检查会话、时钟、文件锁及扩展代码。授权、设置、监控登记和回调均为可控测试替身。[Xcode 27.1 检查](https://github.com/JoJoJoinme/ZenPoC/actions/runs/49051259710)已通过两个版本的归档和 iOS 27.2 模拟器的 [12 个主备窗口检查](validation/apple/results/next-interval-ios-27.2.json)。模拟器的时间窗口计算只验证 DeviceActivitySchedule.nextInterval，不代表系统一定登记或按时唤醒扩展。

[早期模拟器授权记录](validation/apple/results/consent/README.md) 停在系统要求设备认证的界面。新版本启动会话还必须由用户在系统选择器选择具体 App。真正的屏蔽、电话与信息可用性、离线重启和自动解除需要签名构建及 iPhone 实测。

## 实现要点

- App/SessionModel 在主执行器读取授权。冷启动时待确认的授权保留原会话，允许清理过期规则，禁止新建限制。
- Shared/ZenEngine 在施加限制前确认主、备两条登记，并复核命名设置存储。写入未确认时只撤回新规则。只有调试界面允许添加重叠规则，保留名单按交集计算。
- 主监控截止于原定时间。备用窗口在截止 60 秒后开始，持续 16 分钟。短时试验依赖已开始的 16 分钟窗口，必须用 16 分钟组对照。
- ZenMonitor 和 ZenShieldAction 在主程序关闭时仍可由 iOS 调用。主程序、监控和按钮扩展共享本机记录和文件锁，屏蔽界面扩展只负责文案与显示。所有恢复入口核对同一时限。
