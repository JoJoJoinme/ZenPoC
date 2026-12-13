# 用 iPhone 安装 Zen 专注

你只需要 iPhone 和自己的 Apple、GitHub 账号。GitHub 的 Mac 在云端构建，Apple 负责签名与分发，手机通过 TestFlight 安装。无需电脑、数据线、描述文件代签或越狱。以下以仓库 JoJoJoinme/ZenPoC 为例。

**已提交会员申请时，先从第 1 步查状态。** 在「会员资格」生效、四个分发权限获批之前，先不要创建上传密钥。申请过会员不代表四项权限已经开通。遇到网页缺少按钮，可在 Safari 页面菜单点「请求桌面网站」。

## 1. 确认会员与四个标识符

打开 [Apple Developer 账户](https://developer.apple.com/account/) 的 Membership Details。确认 Apple Developer Program 已生效，记下十位 Team ID。普通免费 Apple 账户无法完成本流程。Apple 会员费以官方页面为准。仓库公开时使用的是 [GitHub 标准构建机](https://docs.github.com/en/billing/concepts/product-billing/github-actions)。

在 [Identifiers](https://developer.apple.com/account/resources/identifiers/list) 中点 **＋ → App Groups**，注册共享组。已有相同条目就直接使用。

**共享组**　group.io.github.jojojoinme.zenpoc

再点 **＋ → App IDs → App → Explicit**，依次注册下表四项。全部勾选标准 Family Controls。标「加入」的条目还要选 **App Groups → Configure**，勾选刚注册的共享组并保存。

| 用途 | Bundle ID | 共享组 |
| --- | --- | --- |
| 主程序 | io.github.jojojoinme.zenpoc | 加入 |
| 到期监控 | io.github.jojojoinme.zenpoc.monitor | 加入 |
| 屏蔽页面 | io.github.jojojoinme.zenpoc.shield | 无需 |
| 屏蔽按钮 | io.github.jojojoinme.zenpoc.action | 加入 |

若名称已被其他团队占用，请先统一修改工程标识符、共享组和申请材料。不要用不匹配的 ID 上传。[查看项目配置](../Config/Signing.xcconfig)

## 2. 申请 Family Controls 分发权限

使用 Account Holder 身份，在各 ID 的 Capability Requests 中申请或通过 [Apple 申请表](https://developer.apple.com/contact/request/family-controls-distribution) 申请 **Family Controls (Distribution)**。主程序和三个扩展都要覆盖。填真实的个人及团队信息，说明是本人主动开始的定时专注，将用于 TestFlight 和 App Store 发行。[复制四段英文用途](family-controls-request.txt)

在每个 ID 的 Capabilities 中查找 **Family Controls → Assigned**。点信息图标，核对 Provisioning Support 包含 App Store 分发。已批准的项目不用重复申请。若仅支持 Development，继续等待或联系 Apple。[Apple 权限说明](https://developer.apple.com/documentation/familycontrols/requesting-the-family-controls-entitlement)

## 3. 建立 App Store Connect 项目

在 [Apps](https://appstoreconnect.apple.com/apps) 点 **＋ → New App**。平台选 iOS，主语言选简体中文，选择主程序 ID。名称建议「Zen 专注」，需确认可用性。SKU 可填 zenpoc-ios。由本人审阅网页上的待处理协议。已有 App 记录时请用原记录。

在 [Users and Access](https://appstoreconnect.apple.com/access/users) 的 **Integrations → App Store Connect API → Team Keys** 创建专用于此流程的团队密钥。第一次可能要先申请 API 访问。授予能上传构建、管理描述文件和使用云管理分发证书的所需权限。Admin 的权限覆盖整个团队，含其他 App，授权前请核对。记录 Key ID、Issuer ID，把只能下载一次的 .p8 文件安全存到「文件」。

[Apple API 密钥说明](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api/) · [云管理分发证书](https://developer.apple.com/help/account/certificates/cloud-managed-certificates/)

### 上手前先对一遍

- Team ID 来自 Apple Developer 的会员页。
- Issuer ID 和 Key ID 来自 App Store Connect 的 Team Keys。前者是一串带连字符的标识，后者是十位标识。
- 私钥是下载的 .p8 文件内容。不要使用 Apple 账户密码、设备解锁密码或验证码代替。

## 4. 在 GitHub 安全保存配置

登录仓库所有者账号，打开 [仓库的 Environments](https://github.com/JoJoJoinme/ZenPoC/settings/environments)。打开 testflight。尚无此项时点 **New environment**，输入 testflight。在 **Deployment branches and tags** 选 **Selected branches and tags**，只加入 master 分支。先确认该分支的写入者和工作流可信，再填写下面四项。

| 所在位置 | 变量名 | 内容 |
| --- | --- | --- |
| Environment variables | APPLE_TEAM_ID | 会员页的十位 Team ID |
| Environment variables | ASC_ISSUER_ID | 团队 API 页的 Issuer ID |
| Environment variables | ASC_KEY_ID | 团队密钥的十位 Key ID |
| Environment secrets | ASC_PRIVATE_KEY | .p8 中含首尾两行的完整文本 |

**私钥只进 Environment secret。** 不要贴到聊天、公开仓库、普通变量或截图中。若「文件」无法预览，可在 iPhone 快捷指令里使用「选择文件 → 从输入中获取文本 → 拷贝至剪贴板」，粘贴到 Secret 后用无关文本覆盖剪贴板。如有泄露立即在 Apple 撤销该密钥。

## 5. 云端上传并安装 5 分钟版

打开 [TestFlight for iPhone](https://github.com/JoJoJoinme/ZenPoC/actions/workflows/testflight.yml)，点 Run workflow，选择 master。第一次安装选 **upload**，再点运行。只有仓库所有者手动发起的上传才会读取 Apple 配置。

| 操作 | 效果 |
| --- | --- |
| check | 仅检查正式版与内部版归档，不联系 Apple 上传服务 |
| upload | 上传 5 / 16 分钟内部测试版，不能选它送审 |
| upload-release | 上传 30 / 60 / 90 / 120 分钟的正式候选版，仍需本人决定何时送审 |

## 6. 在 TestFlight 里找到构建

打开 [App Store Connect](https://appstoreconnect.apple.com/apps) → 本 App → **TestFlight**，等待 Apple 处理完成。出现出口合规提示时按实际情况核对。点 **Internal Testing** 建立内部测试组，加入自己的 App Store Connect 用户并添加新构建。

安装 Apple 的 [TestFlight](https://apps.apple.com/app/testflight/id899247664)，用获邀账号打开邀请，点「接受 → 安装」。若收到邀请前看不到 App，请先核对处理状态、内部组、构建号和测试账号。网页上的绿色勾可能只代表预检完成。[Apple 内部测试说明](https://developer.apple.com/help/app-store-connect/test-a-beta-version/add-internal-testers/)

若上传失败，先点开失败的步骤。缺变量时回到第 4 步。签名失败时核对四项分发权限、共享组、密钥角色、Team ID、云签名权限及协议。若超时，先去 TestFlight 看本次构建号是否已到达，再决定是否重试。

## 7. 先测短时，再验证正式版

1. 在不依赖紧急通信或导航的空闲时段，打开 Zen，选择 5 分钟，点「设置允许的 App → 允许访问屏幕使用时间」。设备认证只在 iOS 的系统界面完成。
2. 展开分类并选择要保留的具体 App，留一款普通第三方 App 作受限对照。确认后开始。记下预计截止时间。检查保留的 App、对照 App、电话、信息和地图。
3. 先跑一次不重开 Zen 的试验。划掉 Zen，截止前和截止后先打开对照 App。再分别测立即重开 Zen、中途离线重启、关机跨过截止和 16 分钟对照。重启后完成首次解锁。
4. 到期时先不要点按钮。记录 0、15、60、90 秒的状态。仍受限时点「核对结束时间」再开对照 App。必要时打开 Zen 点「重新核对」。仍无法恢复可到系统设置关闭 Zen 的屏幕使用时间权限。紧急情况直接恢复，无需等满 90 秒。

**送审前** 回到第 5 步选 upload-release，先在 TestFlight 装这个构建，核对所有正式时长，重点重复 90 分钟。完成 [真机验收记录](device-tests.md) 后再对照 [上架填写稿](app-store.md) 提交同一构建。任何手动恢复都单独记录，不能算自动恢复成功。
