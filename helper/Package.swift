// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "aside-helper",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "aside-helper", targets: ["aside-helper"])],
    targets: [
        .executableTarget(name: "aside-helper", path: "Sources/aside-helper")
    ]
)
