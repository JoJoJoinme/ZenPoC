# Apple 平台验证

[本轮结论和限制](../RESULTS.md) · [运行编号与文件校验值](results/2026-12-13/index.json) · [iPhone 真机步骤](../../distribution/device-tests.md)

要看一次实验的原始输出，打开 [iOS 27 Acceptance](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/ios-acceptance.yml)，按运行编号打开详情。有人为注入事件、未得到权限或缺少系统对话框的实验会单独标明。GitHub 上的临时下载过期后，仍可检查本目录保存的 JSON、日期表和代码版本。

## 能验证哪些环节

| 手动运行时选用的 mode | 实际运行的内容 | 解读方法 |
| --- | --- | --- |
| compiler-check | 执行 iPhoneOS 的 Release 与 Acceptance 编译，开启完整并发检查并把 Swift 警告当作错误 | 每套检查主程序和 3 个扩展的架构与 SDK。未使用 Apple 分发签名 |
| release-ios-27-0、simulator-restart | 用原 App 安装后启动、终止重开、关闭模拟器再启动。记录每次进程号和磁盘上的窗口报告 | 逐次验证真实 DeviceActivity 的 nextInterval。没有专注会话，也不向系统登记 |
| store-screenshots | 运行正式版，保存 iPhone 16 Pro Max 的首页、设置、说明 | 未授权画面。配合前一行的 iPhone 16 Pro 生成[两组截图](../../distribution/screenshots/README.md) |
| calendar-ios-27-0、calendar-ios-27-1、calendar-boundaries | 临时 App 在 GMT、上海和纽约三个进程时区分别调用系统日期 API | 每个时区 27 个日期 × 6 种时长 × 2 个窗口。每个窗口比较 5 种日期表示。27.1 另用当时支持的机型 |
| shared-storage | 单独构建两个版本，实际覆盖安装，再写入作废标记，关闭和重启模拟器 | 同一个 App Group 中的测试记录不含 App 令牌。额外覆盖 96 个跨年、闰日与夏令时窗口 |
| interface-internal、interface-release | 在项目副本增加 XCTest，检查 App 入口文件与原件一致 | 两个版本各测时长、说明和隐私、Hard 模式切换、严格开关、未授权按钮、辅助功能字号 |
| interface-pending、interface-denial、interface-denial-ios-27-0、interface-approval | 在未授权正式版点系统权限入口，分别检查无弹窗等待、拒绝或允许流程 | 等待期间若出现弹窗就停止无弹窗试验。拒绝试验只点确认属于 Zen 的初次授权提示。之后须观察到「允许访问」可重试、选择与开始都不可用。不会输入密码或验证码 |
| authorization-ios-27-0、authorization-passcode、authorization-minimal | 临时 App 请求个人授权。最小版本跳过设备认证预检和选择器 | 只认 Apple 返回的授权状态。弹出系统提示、设备支持认证都不能等同于已授权 |
| permission-diagnostic、permission-diagnostic-ios-27-0 | 在临时副本给原有失败分支增加系统错误记录 | 未获批准时失败。一次操作后出现了[输入 iPhone 解锁密码](results/2026-12-13/diagnostic-passcode/authentication.png)的页面，观察到此为止 |
| settings-readback、settings-readback-ios-27-0 | 仅在全新、未授权模拟器里，短暂写入整机防删除及自动时间两项，再清理、终止进程、重装 | 核对另一个存储实例的读值和 App Group 中的随机标记。只有清理确认完成后才卸载。没有运行专注会话 |
| settings-menu、settings-menu-ios-27-0 | 对比临时测试 App 图标上的移除选项。基线、写入后结束进程、重启、清理后分别观察 | 不点击确认删除，不申请授权，也不选择 App。此项不能代替签名 iPhone 上的卸载测试 |
| settings-discard、settings-discard-ios-27-0 | 在新模拟器安装随机命名的空白测试程序，写两项设置，确认名字一致后从主屏实际删除。核对系统安装列表，再重装 | 既不申请授权，也没有会话或应用令牌。单测同名存储的读值和直接清理 |
| settings-reinstall、settings-reinstall-ios-27-0 | 重做上述删除重装流程，改用产品自己的前台恢复逻辑读取及清理 | 检查旧标记消失、空会话、清理前后「恢复中」到「空闲」的变化，不表示已授权的系统限制在卸载后继续生效 |
| settings-category、settings-category-ios-27-0 | 给上述独立的卸载对照加上真实的类别屏蔽请求，不传任何例外令牌。另建无屏幕时间功能的示例 App，比较请求前、进程退出后和删除后，从主屏点击图标、进入并使用按钮的结果 | 这是刻意不申请权限的负向对照。使用一次性模拟器，下发空例外不属于产品可接受的名单。主程序要有至少一个有效例外才会开始 |
| settings-visibility | 在全新 iOS 27.2 模拟器打开系统设置，写入前后均查看「通用」 | 未在浏览到的页面找到日期时间和储存空间入口。只记录画面，不改动系统设置中的选项 |
| timer-unapproved、timer-unapproved-ios-27-0 | 在全新模拟器尝试登记两个无使用阈值的空时段，之后清理 | 不申请授权、不选 App、不下发任何限制。单独记录系统拒绝、成功返回和回读值 |
| process-primary、process-warning、process-backup | 两个独立实验 App 共享真实 App Group，运行 5 分钟，结束第一个进程，重启模拟器，第二个进程先只读再触发主结束、备用预警或备用开始 | 授权、登记、屏蔽与整机保护使用测试替身。事件由测试程序在目标时间主动触发，不代表 iOS 自动唤醒或系统放行 |
| expiry-ended、expiry-ended-ios-27-0、expiry-warning、expiry-backup、expiry-backup-ready | 临时 App 使用真实系统存储，预置无令牌的 Hard 记录，写入 App 屏蔽、网站类别、网页过滤及两项严格保护。终止、重启模拟器、另起进程只读检查。到期后直接调用原 ZenMonitor 方法，再换进程核对。ready 对照提前启动调用端，等到目标时刻再调用 | 验证五项请求的过期清理。合成数据不经过产品的开始流程，没取得授权、没登记时段，也没让系统启动扩展。历史记录只覆盖原三项请求，不代表 Safari 已实际受限或已准点放行 |
| flow-internal、flow-release | 在独立测试包运行原 SwiftUI 入口、SessionModel 和共享代码，以测试选项代替授权与系统选择器 | UI 和文件写入实际运行，屏幕使用时间服务被替换。这类画面不能用作商店素材或真实系统授权证据 |

### 怎样区分几个时间

日期测试保留[每个请求的起止、系统返回的起止及 UTC 对照](results/2026-12-13/calendar.csv)。以 UTC 秒表示绝对时刻，接口按秒接受日期。每个端点误差都须小于 1 秒。预警间隔为 30 秒，备用开始比原定截止晚 45 秒。主窗口和备用窗口独立判断是否跨 UTC 年。

进程实验里，原定到期由启动端写入。读进程在到期前验证同一个开始和截止，再由测试程序尝试在到期时、晚 15 秒或晚 45 秒启动读进程。真实启动开销计入记录。清理后再启动一个新进程，验证落盘状态。关闭模拟器与强制重启实机行为可能不同。三次试验中，模拟器重启后读到的系统运行时间继续增加。另用[离线 Linux 虚拟机](../host/guest/README.md)单测运行时间归零。实际放行还需在目标设备上直接打开受限 App 验证。

## 复核方法

在仓库根目录执行下列命令，使用 Python 3.10 或更新版本。第一条用本地证据复算并核对本版产品源码。查看历史提交时，可去掉 `--current` 只核对记录的内部一致性。

~~~bash
python3 -B validation/verify_results.py --current
python3 -B -m unittest discover -s distribution -v
~~~

重新运行原生实验时，使用已装有 Xcode 27 的 Mac 和相应模拟器，或在上述公开仓库手动选择一个 mode。工作流使用 GitHub 标准托管环境，未配置定时执行。私有仓库、其他类型运行器及外部服务的计费规则可能不同。[GitHub 计费说明](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

下列示例仅在 Mac 上运行，分别使用不同输出目录。它们不需要会员密钥，不会上传至 Apple。只用全新的测试模拟器，勿在个人设备上运行测试替身。

~~~bash
output="$(mktemp -d)"
python3 -B validation/apple/check.py sdk --channel release --require-sdk-major 27 --strict-concurrency --report "$output/strict.json"
python3 -B validation/apple/storage/dates.py "$output/dates"
python3 -B validation/apple/storage/verify.py "$output/storage"
python3 -B validation/apple/storage/readback.py "$output/settings"
python3 -B validation/apple/storage/removal.py "$output/menus"
python3 -B validation/apple/storage/removal.py "$output/settings-pages" --preferences
python3 -B validation/apple/storage/discard.py "$output/discard"
python3 -B validation/apple/storage/discard.py "$output/reinstall" --recover
python3 -B validation/apple/storage/discard.py "$output/category" --category
python3 -B validation/apple/process/verify.py "$output/primary" --trigger primary
python3 -B validation/apple/storage/expiry.py "$output/cleanup" --route ended
python3 -B validation/apple/storage/expiry.py "$output/backup" --route backup
python3 -B validation/apple/storage/expiry.py "$output/ready" --route backup --ready
python3 -B validation/apple/interface/verify.py "$output/interface" --channel release
~~~

### 测试与正式包的隔离

- 原生权限实验的临时项目、空时段监控、界面测试均在运行器临时目录制作。仓库中的正式工程没有这些入口。
- 使用替身的独立 App 使用单独的包名和随机 App Group。编译后核对链接库，发现引用真实的三个屏幕使用时间框架就停止。实验不会修改系统屏蔽设置。
- 发布流程是独立的 [TestFlight 工作流](../../.github/workflows/testflight.yml)。其中 `check` 不需要签名材料。上传前先按[手机指南](../../distribution/iphone.md)确认团队、四个授权和签名配置。
