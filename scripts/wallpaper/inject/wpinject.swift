import Foundation
import AppKit
import QuartzCore
#if canImport(Darwin)
import Darwin
#endif

final class Pad {
    var p0: UInt64 = 0; var p1: UInt64 = 0; var p2: UInt64 = 0; var p3: UInt64 = 0
    var p4: UInt64 = 0; var p5: UInt64 = 0; var p6: UInt64 = 0; var p7: UInt64 = 0
    var p8: UInt64 = 0; var p9: UInt64 = 0; var p10: UInt64 = 0; var p11: UInt64 = 0
    var p12: UInt64 = 0; var p13: UInt64 = 0; var p14: UInt64 = 0; var p15: UInt64 = 0
    var p16: UInt64 = 0; var p17: UInt64 = 0; var p18: UInt64 = 0; var p19: UInt64 = 0
    var p20: UInt64 = 0; var p21: UInt64 = 0; var p22: UInt64 = 0; var p23: UInt64 = 0
    var p24: UInt64 = 0; var p25: UInt64 = 0; var p26: UInt64 = 0; var p27: UInt64 = 0
    var p28: UInt64 = 0; var p29: UInt64 = 0; var p30: UInt64 = 0; var p31: UInt64 = 0
}

extension Pad {
    @_silgen_name("$s9Wallpaper0A7ManagerCACycfc")
    func mgrInit() -> AnyObject
    @_silgen_name("$s9Wallpaper0A7ManagerC15makeMainDisplayyy10Foundation4UUIDVF")
    func makeMainDisplay(_ display: UUID)
    @_silgen_name("$s9Wallpaper0A7ManagerC14makeFirstSpace5space7displayySS_10Foundation4UUIDVtKF")
    func makeFirstSpace(space: String, display: UUID) throws
    @_silgen_name("$s9Wallpaper0A16DisplayAssertionC7display9spaceNameAC10Foundation4UUIDV_SStYaKcfC")
    func daAlloc(display: UUID, spaceName: String) async throws -> AnyObject
}

@_silgen_name("$s9Wallpaper0A16DisplayAssertionCMa")
func daMetadata(_ request: UInt) -> UnsafeMutableRawPointer
@_silgen_name("$s9Wallpaper0A7ManagerCMa")
func mgrMetadata(_ request: UInt) -> UnsafeMutableRawPointer

func wpLog(_ s: String) {
    let line = s + "\n"
    if let fh = FileHandle(forWritingAtPath: "/Users/gg/gg-wallpaper-fix/wpinject.log") {
        fh.seekToEndOfFile()
        fh.write(line.data(using: .utf8)!)
        fh.closeFile()
    } else {
        try? line.write(toFile: "/Users/gg/gg-wallpaper-fix/wpinject.log", atomically: false, encoding: .utf8)
    }
}

@_cdecl("wpinject_start")
public func wpinject_start() {
    Thread.detachNewThread {
        Thread.sleep(forTimeInterval: 8)
        wpLog("inject thread start v4 pid=\(ProcessInfo.processInfo.processIdentifier)")
        let handle = dlopen("/System/Library/PrivateFrameworks/Wallpaper.framework/Wallpaper", RTLD_NOW)
        wpLog("dlopen: \(handle != nil)")
        guard let display = UUID(uuidString: "1D76E89C-7A28-32B8-8C8B-DA61AFA7F650") else { return }
        _ = mgrMetadata(0)
        let mgrPad = Pad()
        let manager = mgrPad.mgrInit()
        wpLog("manager init done")
        mgrPad.makeMainDisplay(display)
        wpLog("makeMainDisplay done")
        do {
            try mgrPad.makeFirstSpace(space: "", display: display)
            wpLog("makeFirstSpace ok")
        } catch {
            wpLog("makeFirstSpace threw: \(error)")
        }
        let meta = daMetadata(0)
        let daSelf = unsafeBitCast(meta, to: Pad.self)
        Task { @MainActor in
            do {
                let assertion = try await daSelf.daAlloc(display: display, spaceName: "")
                wpLog("DisplayAssertion created")
                let base = Unmanaged.passUnretained(assertion).toOpaque()
                let layerPtr = UnsafeMutableRawPointer(bitPattern: base.load(fromByteOffset: 56, as: UInt.self))!
                let layer = Unmanaged<CALayer>.fromOpaque(layerPtr).takeUnretainedValue()
                wpLog("layer: \(layer)")
                let wins = NSApplication.shared.windows
                wpLog("windows: \(wins.count)")
                for w in wins {
                    wpLog("win level=\(w.level.rawValue) frame=\(w.frame) title=\(w.title) class=\(type(of: w)) visible=\(w.isVisible)")
                }
                if let target = wins.first(where: { $0.frame.width >= 1900 && $0.frame.height >= 1000 }) {
                    layer.frame = target.contentView?.bounds ?? CGRect(x: 0, y: 0, width: 1920, height: 1080)
                    target.contentView?.wantsLayer = true
                    target.contentView?.layer?.insertSublayer(layer, at: 0)
                    wpLog("layer added to fullscreen window level=\(target.level.rawValue)")
                } else {
                    wpLog("no fullscreen window found")
                }
                try? await Task.sleep(nanoseconds: 3_600_000_000_000)
                _ = assertion
                _ = manager
            } catch {
                wpLog("DisplayAssertion threw: \(error)")
            }
        }
    }
}
