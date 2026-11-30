// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "ata",
    platforms: [.macOS("14.2")],
    targets: [
        .target(name: "AtaCore"),
        .executableTarget(name: "ata-rec", dependencies: ["AtaCore"]),
        .executableTarget(name: "AtaBar", dependencies: ["AtaCore"]),
    ]
)
