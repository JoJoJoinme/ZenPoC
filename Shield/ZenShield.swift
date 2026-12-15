import ManagedSettings
import ManagedSettingsUI
import UIKit

final class ZenShield: ShieldConfigurationDataSource {
    private var zenConfiguration: ShieldConfiguration {
        ShieldConfiguration(
            backgroundColor: .systemBackground,
            icon: UIImage(systemName: "moon.fill"),
            title: .init(text: "专注进行中", color: .label),
            subtitle: .init(text: "到期后，点下方按钮再打开 App 或重新加载网页。若仍受限，请打开「Zen 专注」重试。", color: .secondaryLabel),
            primaryButtonLabel: .init(text: "核对结束时间", color: .white),
            primaryButtonBackgroundColor: .systemIndigo
        )
    }

    override func configuration(shielding application: Application) -> ShieldConfiguration {
        zenConfiguration
    }

    override func configuration(shielding application: Application, in category: ActivityCategory) -> ShieldConfiguration {
        zenConfiguration
    }

    override func configuration(shielding webDomain: WebDomain) -> ShieldConfiguration {
        zenConfiguration
    }

    override func configuration(shielding webDomain: WebDomain, in category: ActivityCategory) -> ShieldConfiguration {
        zenConfiguration
    }
}
