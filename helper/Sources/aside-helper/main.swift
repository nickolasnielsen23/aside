import Foundation
import AppKit
import Carbon.HIToolbox
import ScreenCaptureKit
import CoreMedia
import AVFoundation
import WebKit

func err(_ s: String) {
    FileHandle.standardError.write((s + "\n").data(using: .utf8)!)
}

setvbuf(stdout, nil, _IONBF, 0)
signal(SIGPIPE, SIG_IGN)

// Exit when the parent (Aside) goes away, so an orphaned helper never keeps
// holding the global hotkeys or the audio stream.
let parentPID = getppid()
let parentWatch = DispatchSource.makeTimerSource(queue: .global())
parentWatch.schedule(deadline: .now() + 1, repeating: 1)
parentWatch.setEventHandler {
    if getppid() != parentPID { exit(0) }
}
parentWatch.resume()

let args = Array(CommandLine.arguments.dropFirst())
guard let cmd = args.first else {
    err("usage: aside-helper audio [--app <bundle-id>]... | hotkeys | displays")
    exit(64)
}

// MARK: displays

func runDisplays() {
    var count: UInt32 = 0
    CGGetActiveDisplayList(0, nil, &count)
    var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
    CGGetActiveDisplayList(count, &ids, &count)
    ids = Array(ids.prefix(Int(count)))
    let mainID = CGMainDisplayID()
    // main first, then the rest in list order (matches screencapture -D)
    ids.sort { a, b in (a == mainID ? 0 : 1) < (b == mainID ? 0 : 1) }
    // sort isn't stable guaranteed; rebuild explicitly
    let ordered = [mainID] + ids.filter { $0 != mainID }
    var out: [[String: Any]] = []
    for (i, id) in ordered.enumerated() {
        var name = "Display \(id)"
        if let s = NSScreen.screens.first(where: {
            ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id
        }) { name = s.localizedName }
        var w = 0, h = 0
        if let mode = CGDisplayCopyDisplayMode(id) { w = mode.pixelWidth; h = mode.pixelHeight }
        else { w = CGDisplayPixelsWide(id); h = CGDisplayPixelsHigh(id) }
        out.append(["index": i + 1, "id": Int(id), "name": name, "width": w, "height": h, "main": id == mainID])
    }
    let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
}

// MARK: hotkeys

nonisolated(unsafe) var hotkeyNames: [UInt32: String] = [:]

func runHotkeys() -> Never {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)

    var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    let status = InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
        var hk = EventHotKeyID()
        GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                          nil, MemoryLayout<EventHotKeyID>.size, nil, &hk)
        if let name = hotkeyNames[hk.id] {
            FileHandle.standardOutput.write((name + "\n").data(using: .utf8)!)
        }
        return noErr
    }, 1, &spec, nil, nil)
    if status != noErr { err("InstallEventHandler failed: \(status)") }

    let mods = UInt32(controlKey | optionKey)
    let keys: [(String, Int, String)] = [
        ("ask", kVK_ANSI_A, "A"), ("screen", kVK_ANSI_S, "S"),
        ("deeper", kVK_ANSI_D, "D"), ("clear", kVK_ANSI_X, "X"),
        ("mute", kVK_ANSI_M, "M"),
        ("ui_scroll_up", kVK_UpArrow, "Up"), ("ui_scroll_down", kVK_DownArrow, "Down"),
        ("ui_prev", kVK_LeftArrow, "Left"), ("ui_next", kVK_RightArrow, "Right"),
    ]
    for (i, k) in keys.enumerated() {
        let id = UInt32(i + 1)
        hotkeyNames[id] = k.0
        var ref: EventHotKeyRef?
        let hid = EventHotKeyID(signature: OSType(0x41534445), id: id)
        let s = RegisterEventHotKey(UInt32(k.1), mods, hid, GetApplicationEventTarget(), 0, &ref)
        if s != noErr { err("failed to register ctrl+opt+\(k.2) (\(k.0)): OSStatus \(s)") }
    }
    err("ready")
    app.run()
    exit(0)
}

// MARK: overlay
// A floating panel that macOS excludes from screen capture (sharingType = .none), so it can
// sit over a shared screen without appearing in Zoom/Meet/screenshots.

final class OverlayPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// The overlay never steals focus, so its first click would normally only focus it;
/// accept it so buttons (A+/A-, Ask, ...) respond on the first click.
final class FirstClickWebView: WKWebView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class DragStrip: NSView {
    override var mouseDownCanMoveWindow: Bool { true }
    // Borderless non-activating panels ignore mouseDownCanMoveWindow; drag explicitly.
    override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func draw(_ dirtyRect: NSRect) {
        NSColor(white: 1, alpha: 0.28).setFill()
        NSBezierPath(roundedRect: NSRect(x: bounds.midX - 18, y: bounds.midY - 1.5, width: 36, height: 3),
                     xRadius: 1.5, yRadius: 1.5).fill()
    }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
}

nonisolated(unsafe) var overlayPanel: NSPanel?

func runOverlay(_ rest: [String]) -> Never {
    var urlStr = ""
    var visible = false, testPattern = false
    var i = 0
    while i < rest.count {
        switch rest[i] {
        case "--url": i += 1; if i < rest.count { urlStr = rest[i] }
        case "--visible": visible = true
        case "--test-pattern": testPattern = true
        default: break
        }
        i += 1
    }
    if urlStr.isEmpty && !testPattern { err("overlay: --url required"); exit(64) }

    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    let w: CGFloat = 460, h: CGFloat = 560
    let vf = (NSScreen.screens.first ?? NSScreen.main!).visibleFrame
    let rect = NSRect(x: vf.maxX - w - 16, y: vf.maxY - h - 16, width: w, height: h)
    let panel = OverlayPanel(contentRect: rect,
                             styleMask: [.borderless, .resizable, .nonactivatingPanel],
                             backing: .buffered, defer: false)
    panel.level = .floating
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    panel.hidesOnDeactivate = false
    panel.sharingType = visible ? .readOnly : .none
    panel.alphaValue = 1.0  // fully opaque: readable over whatever is behind it
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.hasShadow = true
    panel.isMovableByWindowBackground = false
    panel.minSize = NSSize(width: 320, height: 240)
    panel.isReleasedWhenClosed = false
    if !testPattern { panel.setFrameAutosaveName("AsideOverlay") }

    let fx = NSVisualEffectView(frame: NSRect(origin: .zero, size: rect.size))
    fx.material = .hudWindow
    fx.blendingMode = .behindWindow
    fx.state = .active
    fx.appearance = NSAppearance(named: .vibrantDark)
    fx.wantsLayer = true
    fx.layer?.cornerRadius = 12
    fx.layer?.masksToBounds = true
    fx.autoresizingMask = [.width, .height]
    panel.contentView = fx

    let stripH: CGFloat = 20
    let strip = DragStrip(frame: NSRect(x: 0, y: fx.bounds.height - stripH, width: fx.bounds.width, height: stripH))
    strip.autoresizingMask = [.width, .minYMargin]

    let web = FirstClickWebView(frame: NSRect(x: 0, y: 0, width: fx.bounds.width, height: fx.bounds.height - stripH),
                        configuration: WKWebViewConfiguration())
    web.autoresizingMask = [.width, .height]
    web.setValue(false, forKey: "drawsBackground")
    // Always render the page in dark mode (prefers-color-scheme: dark), even if macOS is in
    // Light mode; light text on the dark panel is what keeps it readable.
    web.appearance = NSAppearance(named: .darkAqua)
    fx.addSubview(web)
    fx.addSubview(strip)

    if testPattern {
        fx.material = .underWindowBackground
        fx.layer?.backgroundColor = NSColor(srgbRed: 1, green: 0, blue: 0, alpha: 1).cgColor
        web.loadHTMLString("<html><body style='margin:0;background:#FF0000'></body></html>", baseURL: nil)
        // fully opaque red for the capture test
        fx.state = .inactive
        fx.isHidden = false
    } else if let u = URL(string: urlStr) {
        web.load(URLRequest(url: u))
    }
    overlayPanel = panel
    panel.orderFrontRegardless()

    // Ctrl+Opt+H toggles the panel.
    var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
        DispatchQueue.main.async {
            guard let p = overlayPanel else { return }
            if p.isVisible { p.orderOut(nil) } else { p.orderFrontRegardless() }
        }
        return noErr
    }, 1, &spec, nil, nil)
    var ref: EventHotKeyRef?
    let hid = EventHotKeyID(signature: OSType(0x41534F56), id: 1)
    let s = RegisterEventHotKey(UInt32(kVK_ANSI_H), UInt32(controlKey | optionKey), hid,
                                GetApplicationEventTarget(), 0, &ref)
    if s != noErr { err("failed to register ctrl+opt+H (overlay toggle): OSStatus \(s)") }
    err("ready")
    app.run()
    exit(0)
}

// MARK: audio

final class AudioOut: NSObject, SCStreamOutput, SCStreamDelegate {
    var warnedFormat = false
    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, sb.isValid, CMSampleBufferGetNumSamples(sb) > 0,
              let fd = CMSampleBufferGetFormatDescription(sb),
              let asbdPtr = CMAudioFormatDescriptionGetStreamBasicDescription(fd) else { return }
        let asbd = asbdPtr.pointee
        let frames = CMSampleBufferGetNumSamples(sb)
        let chans = Int(asbd.mChannelsPerFrame)
        let nonInterleaved = (asbd.mFormatFlags & kAudioFormatFlagIsNonInterleaved) != 0
        var sizeNeeded = 0
        CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sb, bufferListSizeNeededOut: &sizeNeeded, bufferListOut: nil, bufferListSize: 0,
            blockBufferAllocator: nil, blockBufferMemoryAllocator: nil, flags: 0, blockBufferOut: nil)
        let raw = UnsafeMutableRawPointer.allocate(byteCount: sizeNeeded, alignment: 16)
        defer { raw.deallocate() }
        let ablPtr = raw.bindMemory(to: AudioBufferList.self, capacity: 1)
        var block: CMBlockBuffer?
        let st = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sb, bufferListSizeNeededOut: nil, bufferListOut: ablPtr, bufferListSize: sizeNeeded,
            blockBufferAllocator: nil, blockBufferMemoryAllocator: nil,
            flags: kCMSampleBufferFlag_AudioBufferList_Assure16ByteAlignment, blockBufferOut: &block)
        guard st == noErr else { return }
        let abl = UnsafeMutableAudioBufferListPointer(ablPtr)
        guard asbd.mFormatID == kAudioFormatLinearPCM, asbd.mBitsPerChannel == 32,
              (asbd.mFormatFlags & kAudioFormatFlagIsFloat) != 0 else {
            if !warnedFormat { warnedFormat = true; err("unexpected audio format; expected Float32 PCM") }
            return
        }
        var mono = [Float](repeating: 0, count: frames)
        if nonInterleaved {
            for b in abl {
                guard let p = b.mData?.assumingMemoryBound(to: Float.self) else { continue }
                let n = min(frames, Int(b.mDataByteSize) / 4)
                for i in 0..<n { mono[i] += p[i] }
            }
            if abl.count > 1 { let inv = 1 / Float(abl.count); for i in 0..<frames { mono[i] *= inv } }
        } else if let b = abl.first, let p = b.mData?.assumingMemoryBound(to: Float.self) {
            let n = min(frames, Int(b.mDataByteSize) / (4 * max(chans, 1)))
            for i in 0..<n {
                var s: Float = 0
                for c in 0..<chans { s += p[i * chans + c] }
                mono[i] = s / Float(max(chans, 1))
            }
        }
        // Resample to 16k if needed (box-average decimation).
        var samples = mono
        let sr = asbd.mSampleRate
        if sr > 16000.5 {
            let ratio = sr / 16000.0
            let outN = Int(Double(frames) / ratio)
            var o = [Float](repeating: 0, count: outN)
            for j in 0..<outN {
                let a = Int(Double(j) * ratio), b = min(frames, Int(Double(j + 1) * ratio))
                var s: Float = 0
                if b > a { for k in a..<b { s += mono[k] }; s /= Float(b - a) }
                o[j] = s
            }
            samples = o
        }
        var out = [Int16](repeating: 0, count: samples.count)
        for i in 0..<samples.count {
            out[i] = Int16(max(-1, min(1, samples[i])) * 32767).littleEndian
        }
        let data = out.withUnsafeBytes { Data($0) }
        writeAll(data)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        err("stream stopped: \(error.localizedDescription)")
        exit(1)
    }
}

func writeAll(_ data: Data) {
    data.withUnsafeBytes { (buf: UnsafeRawBufferPointer) in
        var off = 0
        while off < buf.count {
            let n = write(1, buf.baseAddress! + off, buf.count - off)
            if n < 0 {
                if errno == EINTR { continue }
                exit(0) // EPIPE / closed stdout
            }
            off += n
        }
    }
}

nonisolated(unsafe) var keepStream: SCStream?
nonisolated(unsafe) var keepOut: AudioOut?

func runAudio() {
    var apps: [String] = []
    var i = 1
    while i < args.count {
        if args[i] == "--app", i + 1 < args.count { apps.append(args[i + 1]); i += 2 } else { i += 1 }
    }
    Task {
        do {
            let content: SCShareableContent
            do {
                content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            } catch {
                err("Screen capture unavailable: \(error.localizedDescription)")
                err("Grant Screen Recording to your terminal app in System Settings > Privacy & Security")
                exit(2)
            }
            guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
                err("No display found"); exit(1)
            }
            var filter = SCContentFilter(display: display, excludingWindows: [])
            if !apps.isEmpty {
                let matched = content.applications.filter { apps.contains($0.bundleIdentifier) }
                if matched.isEmpty {
                    err("none of the requested apps are running (\(apps.joined(separator: ", "))); capturing all system audio")
                } else {
                    filter = SCContentFilter(display: display, including: matched, exceptingWindows: [])
                    err("capturing audio from: \(matched.map { $0.bundleIdentifier }.joined(separator: ", "))")
                }
            }
            let cfg = SCStreamConfiguration()
            cfg.capturesAudio = true
            cfg.excludesCurrentProcessAudio = true
            cfg.sampleRate = 16000
            cfg.channelCount = 1
            cfg.width = 2
            cfg.height = 2
            cfg.minimumFrameInterval = CMTime(value: 1, timescale: 1)
            let out = AudioOut()
            let stream = SCStream(filter: filter, configuration: cfg, delegate: out)
            try stream.addStreamOutput(out, type: .audio, sampleHandlerQueue: DispatchQueue(label: "audio"))
            try stream.addStreamOutput(out, type: .screen, sampleHandlerQueue: DispatchQueue(label: "video"))
            keepStream = stream; keepOut = out
            try await stream.startCapture()
            err("ready")
        } catch {
            let msg = error.localizedDescription
            err("audio capture failed: \(msg)")
            if msg.lowercased().contains("declined") || msg.lowercased().contains("permission") || msg.lowercased().contains("tcc") {
                err("Grant Screen Recording to your terminal app in System Settings > Privacy & Security")
                exit(2)
            }
            exit(1)
        }
    }
    dispatchMain()
}

switch cmd {
case "displays": runDisplays()
case "hotkeys": runHotkeys()
case "audio": runAudio()
case "overlay": runOverlay(Array(args.dropFirst()))
default:
    err("unknown command: \(cmd)"); exit(64)
}
