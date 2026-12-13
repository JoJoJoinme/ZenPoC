# Zen 专注

在自己的 iPhone 上选好需要保留的 App、时长和保护范围，确认后开始。专注期间，Zen 内没有提前结束或降级按钮。到期后只撤销 Zen 自己的设置。

[只用 iPhone 安装](distribution/iphone.md) · [手机指南](distribution/Zen-iPhone-Guide.pdf) · [分发权限申请](distribution/family-controls-request.txt) · [云端构建](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)

## 一次专注能保护到什么程度

| 能力 | 普通专注 | 严格保护（新会话默认开启，开始前可关闭） |
| --- | --- | --- |
| App 限制 | 选择 1 到 50 个具体 App，限制其他受支持的 App | 相同，需在确认框再次同意严格保护 |
| 禁止删除 App | 不请求 | 请求在整台 iPhone 上限制删除 App，也会影响 Zen 以外的 App |
| 防止改快时钟 | 不请求 | 请求系统使用自动日期与时间 |
| 确认撤权 | 结束限制，清除旧选择 | 结束限制，清除旧选择，标记中断。恢复授权并重新选择后，只能继续原定剩余时段 |
| 强制重启 | 沿用原截止时间 | 同样沿用原截止，重启后遇到暂时无法登记时多重试一次。首次解锁前读不到受保护文件时不主动清空限制 |
| 恢复目标 | 到期后一分钟内自动恢复 | 同时恢复删除 App 和日期时间设置。到点没有执行机会时，需等系统唤醒或手动核对 |

**已向系统请求和实际生效需要分开验证。** 严格模式启动时会查验主、备监控和三项设置。出现不匹配会撤回这次启动，不能静默变成普通专注。Apple 决定[最终执行哪些设置](https://developer.apple.com/documentation/managedsettings/managedsettingsstore)。[限制删除](https://developer.apple.com/documentation/managedsettings/applicationsettings/denyappremoval-swift.property)作用于整台设备，无法指定只保护 Zen。个人授权没有家长授权附带的防删除能力。「删除 App」「卸载 App」和「从主屏幕移除」需分别验证。

**撤权仍由机主控制。** iOS 27 可在「设置 → 屏幕时间 → 密码与管理」锁定屏幕时间设置，为部分更改增加密码验证。Zen 无法设置、读取或检查密码，也无法要求系统只在这次专注中锁住撤权开关。请实际核对屏幕时间列表和 Zen 的单独设置入口。确认撤权后不沿用旧令牌，也不会未经用户确认再次施加限制。[Apple 个人授权](https://developer.apple.com/videos/play/wwdc2022/110336/) · [iOS 27 密码说明](https://support.apple.com/zh-cn/guide/iphone/create-change-remove-a-screen-time-passcode-iph272b4c4bd/ios) · [撤权后令牌失效](https://developer.apple.com/documentation/familycontrols/familyactivityselection)

**重启后继续限制是验收要求。** 专注使用系统命名存储、本机记录和独立扩展。收到系统回调时，若规则仍有效就重算并修复配置，已过期就清理。若系统丢失设置且没有调起扩展，普通 App 没有开机启动保证。连续计时和原定截止取较早者，系统若仍允许调快时间可能提前放行。Zen 不使用设备管理、账户锁定或设备密码限制。

**一分钟是验收目标。** 主监控在原定截止结束。备用监控计划在截止后 15 秒预警、45 秒开始，给系统保留 15 秒执行余量。每次都先核对时钟，不因早到的预警提前放行。iOS [只在设备使用时调用区间结束回调](https://developer.apple.com/documentation/deviceactivity/deviceactivitymonitor/intervaldidend(for:))。锁屏或关机跨截止时，另记首次解锁和首次可用时间。先开受限 App，再尝试「核对结束时间」或重开 Zen。手动恢复单独记录。内部版的「查看验收记录」列出处理来源与时间，设备实际恢复时间仍按观察填写。遇到问题请按[恢复说明](SUPPORT.md)操作。

## 安装和送审

| 操作 | 产物 | 用途 |
| --- | --- | --- |
| check | ZenApp / Release 和 ZenAcceptance / Acceptance 的无 Apple 身份归档 | 无需密钥，核对两个版本、四个组件、权限声明和发布工具 |
| upload | 内部 TestFlight 专用构建，5、16 分钟 | 先验证严格保护、系统授权、强制重启和恢复 |
| upload-release | 正式候选构建，30、60、90、120 分钟 | 用同一构建在 TestFlight 验收，通过后再由本人提交 App Review |

只有仓库所有者从 master 手动选择上传操作时才会读取 testflight 环境的 Apple 配置。签名要求有效会员、四个显式 App ID 的 Family Controls 分发批准、正确的 App Group、App Store Connect 项目和可用的签名权限。短时试验使用已开始的 16 分钟窗口，需和完整的 16 分钟组对照。不要在需要重要通信或导航时首次测试。

[备忘录速测单](distribution/quick-check.txt) · [真机验收与发布条件](distribution/device-tests.md) · [下载验收表](distribution/Zen-Device-Checks.xlsx) · [上架填写稿](distribution/app-store.md) · [截图状态](distribution/screenshots/README.md) · [隐私政策](PRIVACY.md) · [支持](SUPPORT.md)

## 验证记录

[修复与验证结果](validation/RESULTS.md) · [手机验收报告](distribution/Zen-Verification.pdf) · [主机回归与复现](validation/host/README.md)

主机试验运行项目 Swift 代码，替代授权、监控登记和设置服务，按设定时间送达回调。模拟器可验证编译、界面和调度日期。实际防删除、撤权验证要求、电话与信息可用性、重启后持续限制和自动恢复延迟均须在签名 iPhone 上测量。旧版的[模拟器授权实验](validation/apple/results/consent/README.md)在要求设备认证时停止。
