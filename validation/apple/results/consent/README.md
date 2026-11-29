# iOS 27.2 屏幕使用时间授权实测

使用 Xcode 27.1 和 iPhone 16 Pro 模拟器（iOS 27.2，24B8117），在采用本项目标识符和权限配置的临时测试 App 中调用了 Apple 的个人屏幕使用时间授权接口。

| 操作 | 实际观察 |
| --- | --- |
| 首次请求 | iOS 显示 Zen PoC 的 Screen Time 访问提示。等待 40 秒后请求仍在等待决定。[截图](permission-sheet.png) · [第一次运行](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46287178758) |
| 点击 Continue 一次 | 系统进入第二页，提供「Allow with Passcode」和「Don’t Allow」。页面说明用户可以到系统设置管理访问权限。测试在此停止，最后记录为 Not Determined。[截图](allow-with-passcode.png) · [第二次运行](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46288144838) |

本轮没有输入密码，没有开始 Zen 会话。5 分钟与 16 分钟的监控窗口计算已分别通过。划掉主 App 后持续屏蔽、离线重启、到期自动恢复，以及正在进行的会话能否在设置中被撤权，均需签名构建和真机实测。[窗口计算和原生归档](https://github.com/JoJoJoinme/ZenPoC/actions/runs/46284876182)
