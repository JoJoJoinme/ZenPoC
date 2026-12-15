# Zen 专注

在自己的 iPhone 上选择时长和模式，确认后开始。专注期间，Zen 内没有提前结束或降级按钮。到期后只撤销 Zen 自己的设置。

[只用 iPhone 安装](distribution/iphone.md) · [手机指南](distribution/Zen-iPhone-Guide.pdf) · [分发权限申请](distribution/family-controls-request.txt) · [云端构建](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)

## 选择专注模式

- **自选 App** 是默认模式。逐个选出需要保留的 1 到 50 个 App，限制其余可屏蔽的 App。Zen 不在此模式下过滤网站。
- **Hard 专注** 不需要打开选择器。确认后请求屏蔽所有受支持的 App 和网站，不设置任何自选例外。Safari 本身可能仍能打开。iOS 决定哪些系统功能可用，信息、地图等也可能受限。需要通信或导航时，请选自选模式并核对必要功能。

Hard 使用[网站类别屏蔽](https://developer.apple.com/documentation/managedsettings/shieldsettings/webdomaincategories-swift.property)和[网页内容过滤](https://developer.apple.com/documentation/managedsettings/webcontentsettings/blockedbyfilter-swift.property)。过滤期间 Safari 无痕浏览也会受限。Zen 不记录网址。到期后先重新加载网页，再核对 App 能否打开。真实屏蔽范围和恢复时间需用签名设备验证。

**版本说明**　内部版 1.0 (6.1) 已通过 TestFlight 分发，该构建仅含自选 App 模式。更新不会给旧会话加入 Hard 限制。下方的历史验证记录不代表新模式已通过真机验收。

## 两种模式都可选择严格保护

| 能力 | 普通专注 | 严格保护（新会话默认开启，开始前可关闭） |
| --- | --- | --- |
| App 和网站 | 取决于首页选择的模式 | 模式不变，需在确认框再次同意严格保护 |
| 禁止删除 App | 不请求 | 请求在整台 iPhone 上限制删除 App，也会影响 Zen 以外的 App |
| 防止改快时钟 | 不请求 | 请求系统使用自动日期与时间 |
| 确认撤权 | 结束限制，清除旧选择 | 结束限制并标记中断。重新授权、确认后仅继续原模式的剩余时间。自选模式须重新选择 App |
| 强制重启 | 沿用原截止时间 | 同样沿用原截止，重启后遇到暂时无法登记时多重试一次。首次解锁前读不到受保护文件时不主动清空限制 |
| 恢复目标 | 到期后一分钟内自动恢复 | 同时恢复删除 App 和日期时间设置。到点没有执行机会时，需等系统唤醒或手动核对 |

**向系统写入请求后，还要验证实际效果。** 启动时查验主、备监控、App 屏蔽、两项网站设置和两项整机设置。出现不匹配会撤回这次启动。Apple 决定[最终执行哪些设置](https://developer.apple.com/documentation/managedsettings/managedsettingsstore)。[限制删除](https://developer.apple.com/documentation/managedsettings/applicationsettings/denyappremoval-swift.property)作用于整台设备，无法指定只保护 Zen。个人授权没有家长授权附带的防删除能力。「删除 App」「卸载 App」和「从主屏幕移除」需分别验证。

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

[手机验收报告](distribution/Zen-Verification.pdf) · [16 项结论与失败记录](validation/RESULTS.md) · [分项数据表](distribution/Zen-Test-Results.xlsx) · [Xcode 与模拟器](validation/apple/README.md) · [主机回归](validation/host/README.md) · [离线重启](validation/host/guest/README.md)

- iPhone 16 Pro 模拟器在 iOS 27.0 和 27.2 下都未获得个人授权。主、备监控登记均被系统拒绝。未授权时，防删除和自动时间也能读回已请求。重启模拟器后两项读值仍在，主屏仍显示「删除 App」。实际删除并重装临时程序后，标记消失，旧请求仍可读取。Zen 前台恢复能清空旧设置。[重装记录](validation/apple/results/2026-12-13/reinstall-27.2/discard.json) · [重启后菜单原图](validation/apple/results/2026-12-13/menu-27.2/afterBoot.png)
- 未授权对照里，写入真实的全类别屏蔽后，另一临时 App 仍能从主屏打开并操作。两个版本的首次授权提示分别点「不允许」后，正式版的选择、开始均不可用。[拒绝后的画面](validation/apple/results/2026-12-13/denial-final-27.2/after-decline.png)
- 在独立测试包中三次实际等待 5 分钟，结束主程序、重启模拟器、读取同一截止，分别送入主结束、备用预警、备用开始事件，均能清理模拟限制。另在无网 Linux 虚拟机里实际重启内核。测试程序决定何时调用扩展，不能据此推断 iOS 的唤醒延迟。
- 另用未授权的真实模拟器存储和不含用户选择的合成记录验证过期清理。测试程序直接调用监控代码后，三项请求均能清空。一轮[启动等待超过一分钟](validation/apple/results/2026-12-13/expiry-backup-27.2/expiry.json)，到第 148.34 秒才清理。[提前启动观察进程](validation/apple/results/2026-12-13/expiry-ready-27.2/expiry.json)的一轮在第 45.46 秒读到已清理。未观测系统唤醒。
- 主机刻意漏掉所有回调，或三次事件都因[文件锁占用](validation/host/results/suspension.csv)而失败时，模拟限制可残留超过一分钟。点屏蔽页核对才恢复。
- [调慢时钟再重启](validation/host/results/rollback.csv)也有风险。5 分钟虚拟机样本调慢 90 秒后重启，按外部计时晚 63 秒点屏蔽页仍受限，晚 96 秒再次核对才清理。调回开始前再重启则提前放行。发布前必须用签名设备验证防删除、撤权入口、通信、自动时间、低电量、强制重启连续性及恢复时延。

[设备管理路线的独立核对](validation/management/README.md)只验证了 Apple 公开的字段定义，没有对手机安装管理配置。
