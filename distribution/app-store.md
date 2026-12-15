# Zen 专注 1.0 上架填写稿

用于 App Store Connect 的简体中文版本。先通过 TestFlight 体验 upload-release 上传的构建，并用同一构建送审。5 和 16 分钟专属于内部验收包。

## 产品页

| 字段 | 建议内容 |
| --- | --- |
| 名称 | Zen 专注 |
| 副标题 | 留下需要的 App，安静专注一段时间 |
| 主要语言 | 简体中文 |
| 主分类 | 效率 |
| 可选次分类 | 工具 |
| 版本 | 1.0 |
| 关键词 | 自律,计时器,减少干扰,学习,工作,阅读,应用限制,时间管理,屏幕使用时间 |
| 定价建议 | 免费，无内购和广告 |
| 支持网址 | https://github.com/JoJoJoinme/ZenPoC/blob/master/SUPPORT.md |
| 隐私政策网址 | https://github.com/JoJoJoinme/ZenPoC/blob/master/PRIVACY.md |

先在 Apple 后台核对名称可用性、实际权利人和版权年份。两个网页都应能在目标市场访问。支持页面已有公开反馈渠道。请按投放地区要求提供真实可联系的公开方式，例如专用支持邮箱。审核人员的姓名、国际区号电话和邮箱只在 Apple 后台填写。[Apple 元数据要求](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information/)

### 宣传文本

读书、复习，或完成一件重要的事。选好需要的 App，为自己留出一段不被打扰的时间。

### 描述

想安静工作一小时，又需要保留地图或常用工具？Zen 专注让你决定接下来可以使用哪些 App。

选择 30、60、90 或 120 分钟，允许访问屏幕使用时间。自选模式可以保留需要的 App，其余受支持的 App 将暂时受限。Hard 专注不保留自选 App，同时请求限制所有受支持的 App 和网站，Safari 无痕浏览也会受限。专注期间，Zen 内没有提前结束按钮。

新一轮专注默认开启「严格保护」，开始前可以关闭。确认严格保护后，Zen 还会请求暂时禁止删除这台 iPhone 上的所有 App，并要求自动设置日期与时间。实际效果由 iOS 决定。结束时 Zen 会撤回自己的请求。

你可以随时查看剩余时间和预计结束时间。时段结束时，Zen 会请求系统恢复访问。若恢复延迟，请在屏蔽页核对结束时间，或打开 Zen 重新核对。

无需注册账号。选择和专注记录保存在设备上。你可以在隐私政策页清除本机诊断记录。

本功能需要 Apple 的屏幕使用时间授权。可限制的范围、系统豁免项和其他已有规则由 iOS 决定。开始前请确认所需的通信和出行功能可用。你仍可在系统设置中撤回授权。检测到撤权后，严格专注会中断并清除原选择。原时段结束前可重新授权，自选模式需重新选择 App，确认后恢复原模式的剩余时段。更改系统时间、重启或系统调度可能影响实际生效和结束时间。

## App Review 备注

No Zen account, hardware, subscription, or in-app purchase is required. The interface is in Simplified Chinese. This is a voluntary timer for the device owner using standard individual Family Controls authorization. Please test on an iPhone signed into iCloud that can authorize Screen Time.

1. On the home screen select 30 分钟. Tap 设置允许的 App, then 允许访问屏幕使用时间. Complete Apple's system authentication. If access is denied, no restriction is started.
2. Strict Protection (严格保护) is selected by default for each new timer. Its confirmation asks for temporary device-wide restrictions on deleting apps and manually changing the date and time. These use the public Managed Settings APIs. The user may switch this option off before starting for app shielding only. Zen does not set a passcode or block system revocation.
3. Tap 选择允许的 App. Expand a category and select individual applications, including any essential tools you need. Do not select an entire category or website. Keep one ordinary third-party app outside the selection.
4. Tap 开始 30 分钟专注 and confirm the selected policy. Reopen an allowed app, then the unselected third-party app. The latter should show a system shield. Open Zen to see the timer.
5. There is no in-app early-end control. At expiry try the restricted app first. If a system callback is delayed, tap 核对结束时间 on the shield and open the app again, or reopen Zen for reconciliation. Other Screen Time rules can remain in effect. To end a review session early if needed, revoke Zen's access in iOS Settings > Screen Time. After revoking strict mode access, reopen Zen. Once revocation is detected, old app tokens are removed and the remaining commitment is shown as interrupted, without active limits. If more than 30 seconds remain, 重新设置并继续 allows reauthorization, fresh app selection and explicit confirmation for only the remaining time.
6. The monitor, shield configuration, and shield action extensions are embedded. App selection tokens and session state remain on device. Privacy and support are accessible before granting authorization and during a session via 隐私政策 or 使用说明.
7. For a separate timer, select Hard 专注 on the home screen and tap 设置 Hard 专注. This mode does not use the app picker. It requests all app and web category shields with no exceptions and an all-sites web content filter. The system decides which apps remain available. Safari may launch, but new page loads and private browsing should be restricted. Zen does not record browsing history. Strict Protection is a separate choice. At expiry check website access and app access again.

## 上架前由账户持有人确认

- **隐私问卷**　现有代码没有登录、网络上报、第三方统计或追踪。按此构建及 [Apple 的本机处理定义](https://developer.apple.com/app-store/app-privacy-details/)，若没有其他数据收集实践，可选「否，我们不会从此 App 中收集数据」。主动进入外部支持网页的行为另按网页政策处理。若后续加入 SDK 或上传诊断，重新评估。
- **加密合规**　当前工程无自研或第三方加密功能，仅使用系统能力，已声明 ITSAppUsesNonExemptEncryption 为 false。账户持有人按实际产品和地区复核 [出口合规](https://developer.apple.com/help/app-store-connect/manage-app-information/overview-of-export-compliance/)。
- **年龄分级与内容权利**　按[问卷](https://developer.apple.com/help/app-store-connect/manage-app-information/set-an-app-age-rating/)如实回答。这是一款设备持有人使用的工具，没有面向家长控制儿童的账户系统、开放网页浏览器、聊天、用户生成内容、广告、赌博或医疗建议。最终等级以系统计算和地区要求为准。不要勾选儿童专区，除非产品确实面向儿童并符合该政策。
- **截图**　[查看截图来源及适用范围](screenshots/README.md)。已备好首页、设置和使用说明两套截图。请用签名的正式候选版核对这三页，另补充授权后专注中的实际界面。展示严格保护的范围，避免私人 App 和通知。不能用 5 分钟测试界面宣传正式版。[Apple 截图尺寸](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications/) · [审核指南 2.3.3 和 4.10](https://developer.apple.com/cn/app-store/review/guidelines/)
- **地区、协议与发布方式**　按实际资质选择可售地区。选择中国大陆时，核实[备案和当地合规要求](https://developer.apple.com/help/app-store-connect/reference/app-information/app-information/)。如向欧盟投放，按实际身份完成 Apple 要求的交易者声明。建议手动发布。执行 upload-release 只上传构建，不会提交审核或自动上线。
- **发布条件**　严格保护仍须真机确认防删除、自动时间、普通和强制重启、离线及到期一分钟恢复。屏幕时间密码由用户自行管理，不可宣称能强制禁止撤权。授权丢失期间不应宣称仍在限制，手动恢复不能记作自动恢复。
- **提交**　打开 [App Store Connect](https://appstoreconnect.apple.com/apps)，选择 App 和 iOS 1.0，填写必需字段、截图及价格，选择已验收的 Release 构建，填写本人的审核联系方式和以上备注。确认 [真机验收](device-tests.md) 已通过，再点「添加以供审核」并提交。
