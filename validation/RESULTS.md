# Zen 专注 1.0 修复与验证

2026 年 12 月 13 日。对比 [审查时的代码](https://github.com/JoJoJoinme/ZenPoC/tree/4afe57cc70ee0772f1e428a38316e266ef37e2ee) 和 [本轮 Xcode 检查的代码](https://github.com/JoJoJoinme/ZenPoC/tree/e68e4eebc6c318da34f7a11341b3be358bcdd61b)。

**下一步是 Apple 分发签名和 iPhone 验收。** 本次没有上传 TestFlight，也没有在真机上完成授权、屏蔽或重启实测。[下载手机指南](../distribution/Zen-iPhone-Guide.pdf) · [查看两种机型的界面](../distribution/screenshots/README.md) · [填写真机验收表](../distribution/Zen-Device-Checks.xlsx)

## 本轮修复

| 审查发现 | 当前行为 | 验证方式 |
| --- | --- | --- |
| 冷启动时授权未确定可能提前解除 | 在主执行器读取授权。未知时保留有效规则，允许到期清理，阻止新建限制。确认拒绝后清理。 | 杀进程后启动，分别返回未知、允许、拒绝或请求失败 |
| 重启后多算剩余时间 | 连续计时和原定截止以较早者为准。保存更短的剩余时间，避免再次校时延长。 | 重启读数追上旧值、时区、夏令时、闰日、跨年与多次校时 |
| 写入没有生效却显示成功 | 登记两个监控后提交，读回本应用的设置，失败撤回本次新增规则。 | 忽略写入、登记中途杀进程、两条重叠规则单独到期 |
| 备用监控缺失和共享文件锁超时 | 主程序分别检查主备，补建失败时优先放行。登记放在锁外。屏蔽页核对失败时在支持的系统上请求打开 Zen。 | 丢失单条或全部登记、登记中回调、锁冲突、清除延迟 |
| 空选择与误选整类 | 需保留 1 到 50 个具体 App，启动前二次确认。撤权后清空选择。 | 空集、上限、超限、重叠后没有共同允许项、授权改变 |
| 旧工作流只能出内部包 | upload 导出内部版，upload-release 导出可供送审的候选版。上传前需校验四个签名和描述文件。 | Xcode 归档、两种导出配置测试、错误配置拒绝测试。真实签名和上传待验证。 |

## 真正经过 5 分钟和 16 分钟的主机试验

用 Linux Swift 6.1.2 编译项目中的主程序模型、会话、监控和屏蔽动作代码。系统授权、监控登记和设置存储由测试替身提供，回调由测试程序送达。每种时长均在五个独立环境下登记并强制终止主进程，共结束十个进程。表中「受限」表示模拟配置仍存在。两个时长的结果相同。

| 情境 | 截止前约 10 秒 | 截止时 | 截止后约 61 秒 |
| --- | --- | --- | --- |
| 立即重开，授权待定，到点送达主回调 | 受限 | 已清除 | 已清除 |
| 不重开，只送达主回调 | 受限 | 已清除 | 已清除 |
| 只在到期后送达备用开始回调 | 受限 | 受限 | 已清除 |
| 没有回调，到点打开 Zen | 受限 | 前台恢复 | 已清除 |
| 没有回调，也不打开 Zen | 受限 | 受限 | 仍受限，随后点屏蔽页才清除 |

**无回调且没有用户操作时，代码无法自行运行。** [Apple 的结束回调说明](https://developer.apple.com/documentation/deviceactivity/deviceactivitymonitor/intervaldidend(for:))指出，系统只在设备使用时调用。主、备监控、屏蔽页核对和打开 Zen 都能触发恢复处理。后两种属于手动恢复。实测时必须打开目标 App，核对它是否真的恢复。

[5 分钟原始记录](host/results/5-minutes.json) · [16 分钟原始记录](host/results/16-minutes.json) · [测试代码与复现](host/README.md)

## 时钟与自动测试

- 六种时长、四种初始开机时长、四个重启时点，每个样本停机 30 秒。96 个构造样本中，在原定截止仍算出剩余时间的样本从 44 个降至 0 个。[逐项对照表](host/results/clock-grid.csv)中 before 为审查版，after 为修复版。除第一列为分钟外，其余时间均为秒。样本没有模拟真实重启或系统唤醒，不代表故障率。
- 优先避免到期仍受限。手动调快系统时间可能提前结束，用户也可以撤权或删除 App。没有引入设备管理或防卸载承诺。
- 26 项主机会话回归在常规和优化编译下均通过。四个时区分别验证 72 个日期窗口、4,320 组连续校时读数。13 项构建、分发配置和材料检查通过。分发测试使用模拟签名数据，未使用用户私钥。

## Xcode 和 iOS 模拟器

- [第一轮](https://github.com/JoJoJoinme/ZenPoC/actions/runs/49049246922)完成 Release 和 Acceptance 归档、iPhone 16 Pro 上三张正式界面截图。[第二轮](https://github.com/JoJoJoinme/ZenPoC/actions/runs/49050355093)完成 Release 归档和 iPhone 16 Pro Max 上三张正式界面截图。两次工作流都因额外的调度窗口检查超时而失败。已将计算移入模拟器进程，真机产品不包含此检查。
- [最后一轮](https://github.com/JoJoJoinme/ZenPoC/actions/runs/49051259710)已通过。Xcode 27.1 和 iOS SDK 27.1 分别归档了 Release 与 Acceptance。每个版本的主程序和三个扩展均为 arm64，四个组件的权限声明与预期一致。归档记录中的 10.1 是这次预检的构建号。
- Release 在 iPhone 16 Pro、iOS 27.2 模拟器成功安装并启动。5、16、30、60、90、120 分钟的主窗口与备用窗口共 12 项均符合预期。系统返回的开始、结束值精确到整秒。[查看系统返回值](apple/results/next-interval-ios-27.2.json)
- 归档使用本地临时签章检查主程序和三个扩展的声明，不能安装到 iPhone。模拟器中的日期计算只检查 DeviceActivitySchedule.nextInterval。5 分钟依赖一个已开始的 16 分钟区间，以满足 [最短 15 分钟](https://developer.apple.com/documentation/deviceactivity/deviceactivitycenter/monitoringerror/intervaltooshort) 的窗口要求。调度是否接受、实际执行、回调延迟与白名单效果都必须实测。

## 真机与发布

请按[验收方法](../distribution/device-tests.md)先测内部版 5 和 16 分钟，再测要提交的同一候选构建。首先确认电话、信息、地图以及选中和未选中的 App。划掉主程序、离线重启、关机跨过截止后先打开受限 App，记录恢复时间。出现无故提前放行、重要功能被限制、未生效却显示成功或到期无法恢复时，先暂停发布。[恢复说明](../SUPPORT.md) · [上架填写稿](../distribution/app-store.md)
