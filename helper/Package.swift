// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "aside-helper",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "aside-helper", targets: ["aside-helper"]),
        // The menu-bar app's executable; scripts/build-app.sh wraps it into Aside.app.
        .executable(name: "AsideApp", targets: ["AsideApp"]),
    ],
    targets: [
        .executableTarget(name: "aside-helper", path: "Sources/aside-helper"),
        .executableTarget(name: "AsideApp", path: "Sources/AsideApp"),
    ]
)
