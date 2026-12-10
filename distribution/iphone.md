# 在自己的 iPhone 上安装 Zen

如果已有开发团队给你这个 App 的内部测试邀请，可以直接跳到第 4 步的最后一项。作为测试者，安装和使用 TestFlight 免费。目前项目还没有发出测试邀请。

自己发布时，你可以在 iPhone 上完成设置。GitHub 的 Mac 负责编译、签名和上传，TestFlight 把 App 安装到手机。第一次先做第 1 步，等 Apple 批准后再继续。

## 1. 开通个人会员，申请四个权限

打开 iPhone 的 **Apple Developer** App，在「账户」里用自己的 Apple 账户登录，选择加入 **Apple Developer Program**。个人会员通常按年收费，请以 Apple 显示的本地价格为准。公开仓库使用的标准 GitHub 构建机免费。[Apple 手机入会说明](https://developer.apple.com/help/account/membership/enrolling-in-the-app/) · [GitHub 计费说明](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

在 Apple 的 **Identifiers** 页面，点 **＋ → App Groups**，注册 `group.io.github.jojojoinme.zenpoc`。再用 **＋ → App IDs → App → Explicit** 注册下表四项。每次选择标准 **Family Controls**。标「加入」的三项还需要选择 **App Groups → Configure** 并勾选刚建的共享组。这是工程拟用的名称，Apple 在你注册时确认可用性。若提示重名，保留提示和可用的新主程序 ID，工程中的名称可以统一更换。[Apple 标识符后台](https://developer.apple.com/account/resources/identifiers/list) · [工程签名配置](../Config/Signing.xcconfig)

| 用途 | 可复制的 Bundle ID | App Group |
| --- | --- | --- |
| Zen 主程序 | `io.github.jojojoinme.zenpoc` | 加入 |
| 截止时间监控 | `io.github.jojojoinme.zenpoc.monitor` | 加入 |
| 屏蔽页面 | `io.github.jojojoinme.zenpoc.shield` | 无需 |
| 屏蔽页面按钮 | `io.github.jojojoinme.zenpoc.action` | 加入 |

用本人 **Account Holder** 账号为每一个 ID 申请 **Family Controls (Distribution)**，填写用于 App Store Connect 内部 TestFlight 测试。用途说明可以逐项复制。身份、联系方式和团队要填本人的真实信息。收到 Apple 的结果后，在各个 ID 里看 Family Controls 的状态是否为 **Assigned**，并在 **Provisioning Support** 中核对分发方式。[四段英文申请文案](family-controls-request.txt) · [Apple 申请表](https://developer.apple.com/contact/request/family-controls-distribution) · [Apple 授权说明](https://developer.apple.com/documentation/familycontrols/requesting-the-family-controls-entitlement)

## 2. 在 Apple 创建内测 App 和上传密钥

在 App Store Connect → **Apps → ＋ → New App** 建立 iOS App。选择主程序的 Bundle ID、可用的 App 名称、主要语言和自己的 SKU，例如 `zenpoc-ios`。查看并由本人接受 Apple 要求的待处理协议。[新建 App](https://appstoreconnect.apple.com/apps) · [Apple 操作说明](https://developer.apple.com/help/app-store-connect/create-an-app-record/add-a-new-app)

在 **Users and Access → Integrations → App Store Connect API → Team Keys** 创建专用于这个构建流程的团队密钥。首次使用 API 可能需要 Account Holder 先申请访问。密钥的角色要能上传构建、管理所需描述文件并使用 Apple 云管理分发证书。个人独立开发团队可以选择 **Admin**；这个角色对团队内其他 App 也有权限。记下 **Key ID**、**Issuer ID**，把只能下载一次的 `.p8` 文件存入「文件」。**Team ID** 在 Apple Developer 账户的 Membership Details。[Apple 密钥说明](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api/) · [云管理分发证书](https://developer.apple.com/help/account/certificates/cloud-managed-certificates/) · [Apple Developer 账户](https://developer.apple.com/account/)

## 3. 在自己的 GitHub 仓库保存四项配置

打开 **Settings → Environments → testflight**。若尚未出现，点 **New environment**，输入 `testflight`。在 Deployment branches and tags 中选择 **Selected branches and tags**，添加分支 `master`。手机界面选项不全时，可在 Safari 的页面菜单选择「请求桌面网站」。[打开本仓库的 Environments](https://github.com/JoJoJoinme/ZenPoC/settings/environments)

| 在哪里填 | 名称 | 填什么 |
| --- | --- | --- |
| Environment variables | `APPLE_TEAM_ID` | Membership Details 中的十位 Team ID |
| Environment variables | `ASC_ISSUER_ID` | 团队 API 密钥页面的 Issuer ID |
| Environment variables | `ASC_KEY_ID` | 该密钥的十位 Key ID |
| Environment secrets | `ASC_PRIVATE_KEY` | `.p8` 的完整多行文本，包含 BEGIN 和 END 两行 |

私钥只粘贴到 **Environment secret** 的 Value。若「文件」无法预览文本，可在 iPhone「快捷指令」中使用「选择文件 → 从输入中获取文本 → 拷贝至剪贴板」。公开仓库文件和聊天都不适合存放私钥。

## 4. 点一次上传，然后安装

1. 以仓库所有者账号打开 **TestFlight for iPhone → Run workflow**，分支选 `master`，操作选 **upload**，点运行。默认的 **check** 只检查工程和归档，可以在无 Apple 凭据时运行。[打开上传入口](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)
2. 云端按内部 TestFlight 选项导出 IPA，核对主程序及三个扩展的 Apple 签名、分发描述文件、版本、Family Controls 和共享组，再把已核对的同一份 IPA 上传。若 Apple 报权限或签名错误，先看失败步骤和四个 ID 的分发状态。如果上传时超时，先在 App Store Connect 查看本次构建号有无到达。
3. 在 **App Store Connect → 你的 App → TestFlight** 等待构建处理完成。若页面提示出口合规问题，按实际情况回答。在 **Internal Testing** 创建内部测试组，加入自己的 App Store Connect 用户并添加本次构建。[Apple 内部测试步骤](https://developer.apple.com/help/app-store-connect/test-a-beta-version/add-internal-testers/)
4. 在自己的 iPhone 安装苹果的 **TestFlight**，用同一 Apple 账户打开内部测试邀请，点「接受」「安装」。打开 Zen 后，点「授权屏幕使用时间」，在 iOS 自己的界面完成设备认证。[安装 TestFlight](https://apps.apple.com/app/testflight/id899247664)

## 5. 第一次只测 5 分钟

在 Zen 中点「选择白名单和时长」，保留一款允许的 App，另选一款普通第三方 App 作受限对照。开始 5 分钟 Zen，记下画面中的截止时间。分别打开两款 App，再上划停顿、划掉 Zen。截止前和截止后先直接打开受限 App，期间保持 Zen 关闭。第二轮打开飞行模式并关闭 Wi-Fi，在会话中重启手机，首次解锁后重复检查。电话、信息和地图也要分别检查。

记下是否自行恢复、延迟多久。若仍显示屏蔽页，记下时间，再点「核对时限并返回」并重新打开目标 App。这个结果计作按钮恢复。之后可以打开 Zen →「查看实验日志」，截图保存。首次打开 Zen 才恢复时，把这个时间也记下来。
