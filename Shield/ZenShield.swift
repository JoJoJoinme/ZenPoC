import ManagedSettings
import ManagedSettingsUI
import UIKit

final class ZenShield: ShieldConfigurationDataSource {
    private var zenConfiguration: ShieldConfiguration {
        ShieldConfiguration(
            backgroundColor: .systemBackground,
            icon: UIImage(systemName: "moon.fill"),
            title: .init(text: "Zen 时段", color: .label),
            subtitle: .init(text: "到期后可以核对时限，再重新打开此 App。", color: .secondaryLabel),
            primaryButtonLabel: .init(text: "核对时限并返回", color: .white),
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
