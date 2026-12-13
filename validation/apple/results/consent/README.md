# 屏幕使用时间授权历史记录

以下为早期模拟器的原始观察。[12 月 13 日复测](../../../RESULTS.md)包含当前版本和不同的系统弹窗结果。本页当时尚未完成的步骤以复测记录为准。

## iOS 27.2 屏幕使用时间授权实测

使用 Xcode 27.1 和 iPhone 16 Pro 模拟器（iOS 27.2，24B8117），在采用本项目标识符和权限配置的临时测试 App 中调用了 Apple 的个人屏幕使用时间授权接口。

| 操作 | 实际观察 |
| --- | --- |
| 首次请求 | iOS 显示 Zen PoC 的 Screen Time 访问提示。等待 40 秒后请求仍在等待决定。[截图](permission-sheet.png) · [第一次运行](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46287178758) |
| 点击 Continue 一次 | 系统进入第二页，提供「Allow with Passcode」和「Don’t Allow」。页面说明用户可以到系统设置管理访问权限。测试在此停止，最后记录为 Not Determined。[截图](allow-with-passcode.png) · [第二次运行](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46288144838) |

## 12 月 11 日重测（北京时间）

| 步骤 | 实际观察 |
| --- | --- |
| 直接运行界面测试 | 测试程序编译完成，模拟器启动成功。XCTest 驱动超时，未生成 App 侧授权记录，也没有记录点击「Allow with Passcode」。[第一次重测](https://github.com/JoJoJoinme/ZenPoC/actions/runs/48600915342) |
| 真机架构的 TestFlight 发布预检 | Xcode 27.1 成功归档构建 7.1。脚本读回主程序和三个扩展的权限，确认内部测试导出选项与上传工具参数。本次使用本地归档签章。Apple 分发签名和上传仍待团队授权。[成功的发布预检步骤](https://github.com/JoJoJoinme/ZenPoC/actions/runs/48602906333/job/149353936753#step:3:1) |
| 在授权前独立测量设备认证能力 | 模拟器启动成功，`simctl install` 在 70 秒后超时，探针尚未运行。设备认证能力和 Family Controls 状态均无返回值。[第二次重测](https://github.com/JoJoJoinme/ZenPoC/actions/runs/48602906333/job/149353936753#step:4:1) |

两次重测都没有输入密码或开始 Zen 会话。后续测试脚本已将设备认证探针改为通过 `simctl spawn` 单独运行，它的失败不会跳过后面的界面测试。本轮验证了脚本的成功、异常输出和超时处理。新探针的 Apple 系统调用仍待云端实测。Apple 说明个人授权要求设备设置密码。两次重测的记录无法确定这台模拟器有没有设置密码。[两次运行的事件记录](december-observations.json) · [Apple 的设备密码说明](https://developer.apple.com/documentation/familycontrols/familycontrolserror/authenticationmethodunavailable)

5 分钟与 16 分钟的监控窗口计算已分别通过。划掉主 App 后持续屏蔽、离线重启、到期能否自动恢复，以及正在进行的会话能否在设置中被撤权，均需签名构建和真机实测。[窗口计算和原生归档](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46284876182)

## 云真机与代签

AWS Device Farm 的常规 iOS 真机安装会用通配描述文件重新签名，并移除 App Group 权限。Zen 的主程序、监控扩展和屏蔽动作扩展通过 App Group 共享截止时间。在该签名配置下，云真机无法验证这三个组件按产品配置协作。通过有 Apple 对应授权的团队分发 TestFlight 构建，测试者本人可以免费安装。[AWS 对真机重签的说明](https://docs.aws.amazon.com/devicefarm/latest/developerguide/apps.html) · [Apple 的分发权限要求](https://developer.apple.com/documentation/familycontrols/requesting-the-family-controls-entitlement)
