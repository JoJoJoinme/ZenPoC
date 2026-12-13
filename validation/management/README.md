# 设备管理路线的静态核对

Zen 的商店版本不包含 MDM，不需要用户注册受管理设备。这里仅用脚本核对 [Apple 发布的设备管理规范](https://github.com/apple/device-management/tree/9e7fdbe23990b2551c4b29b39bc8b0de956805eb)。没有生成或安装任何描述文件，也没有连接设备或管理服务器。所有实际效果均未验证。

| 候选方案 | 规范能确认的事 | 对这次验收的影响 |
| --- | --- | --- |
| [配置描述文件的移除时间](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/mdm/profiles/TopLevel.yaml#L141-L161) | RemovalDate 用日期，DurationUntilRemoval 用秒。两者同时存在时规范要求采用较早的时间。PayloadExpirationDate 是到期更新提示 | 不能由此推断受监督的 iPhone 在断网、关机或跨时区后必定按时移除某一组合，尤其不能推断普通 App 的限制有相同能力 |
| [限制删除 App](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/mdm/profiles/com.apple.applicationaccess.yaml#L346) 与 [自动日期时间](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/mdm/profiles/com.apple.applicationaccess.yaml#L4179) | 对 iOS 都要求监督，禁止使用 User Enrollment 下发这些管理项 | 与 ManagedSettings 的同名功能属于不同的权限体系 |
| [禁止启用限制](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/mdm/profiles/com.apple.applicationaccess.yaml#L1383) | 按 Apple 说明，iOS 12 及以后可能直接禁用已开启的屏幕使用时间 | 不应将它作为锁住 Zen 授权的手段 |
| [App 清单](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/mdm/profiles/com.apple.applicationaccess.yaml#L2117) | 旧的 allowListedAppBundleIDs 自 iOS 27.0 起弃用。[声明式管理](https://github.com/apple/device-management/blob/9e7fdbe23990b2551c4b29b39bc8b0de956805eb/declarative/declarations/configurations/app.settings.yaml#L1-L81)要求监督，允许集合取交集，禁止集合取并集 | 旧配置描述文件的顶层移除字段无法证明新声明的离线到期行为。两种机制需要分别验收 |

[核对输出](schema.json)列出三个源文件及其文件摘要。复核时先在本地准备同一提交的 Apple 规范目录，保持原路径。用 Python 3 与 PyYAML 执行下列命令。脚本只读本地规范，产出 JSON 观察表。

~~~bash
result="$(mktemp)"
python3 -B validation/management/check_schema.py "$APPLE_DEVICE_MANAGEMENT" "$result"
cmp "$result" validation/management/schema.json
~~~

若以后有专用受监督测试机和可恢复的管理环境，先验证不影响通信的临时配置、手动解除和到期恢复，再分别测离线、重启以及关机跨截止。记录系统配置消失时刻和第一个实际可用时刻。个人主力机不需要为这轮消费版试验抹机或接受管理。
