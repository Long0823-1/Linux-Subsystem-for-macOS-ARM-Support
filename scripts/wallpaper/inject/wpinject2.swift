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

var gCtxs: [NSObject] = []
var gWin: NSWindow?
var gLayers: [CALayer] = []

func hostWA(layer: CALayer, frame: CGRect, level: Int32, tag: String) {
    let sky = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW)
    func sym<T>(_ n: String, _ t: T.Type) -> T { unsafeBitCast(dlsym(sky, n)!, to: t) }
    typealias NewWin = @convention(c) (Int32, Int32, Float, Float,
        UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, Int32,
        UnsafePointer<UInt32>, UInt32, UnsafeMutablePointer<Int32>,
        UnsafeMutableRawPointer) -> Int32
    typealias TxnCreate = @convention(c) (Int32) -> UnsafeMutableRawPointer
    typealias TxnOrder = @convention(c) (UnsafeMutableRawPointer, Int32, Int32, Int32) -> Void
    typealias TxnLevel = @convention(c) (UnsafeMutableRawPointer, Int32, Int32) -> Void
    typealias TxnRes = @convention(c) (UnsafeMutableRawPointer, Int32, Double) -> Void
    typealias TxnCommit = @convention(c) (UnsafeMutableRawPointer, Int32) -> Void
    typealias TxnProp = @convention(c) (UnsafeMutableRawPointer, Int32, UnsafeRawPointer, UnsafeRawPointer) -> Void
    typealias NewRegion = @convention(c) (UnsafePointer<CGRect>, UnsafeMutablePointer<UnsafeMutableRawPointer?>) -> Int32

    let cid = sym("CGSMainConnectionID", (@convention(c) () -> Int32).self)()
    let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
    let ctx = ctxClass.perform(NSSelectorFromString("remoteContext"))!.takeUnretainedValue() as! NSObject
    gCtxs.append(ctx)
    gLayers.append(layer)

    var shape: UnsafeMutableRawPointer? = nil
    var rect = frame
    _ = sym("CGSNewRegionWithRect", NewRegion.self)(&rect, &shape)
    var opaque: UnsafeMutableRawPointer? = nil
    var nanRect = CGRect(x: CGFloat.nan, y: CGFloat.nan, width: CGFloat.nan, height: CGFloat.nan)
    _ = sym("CGSNewRegionWithRect", NewRegion.self)(&nanRect, &opaque)

    let tags: [UInt32] = [0x00019400, 0x80040040]
    var outWid: Int32 = 0
    let rc = tags.withUnsafeBufferPointer { buf in
        sym("SLSNewWindowWithOpaqueShapeAndContext", NewWin.self)(
            cid, 5, 0, 0, shape, opaque, 0, buf.baseAddress!, 64, &outWid,
            Unmanaged.passUnretained(ctx).toOpaque())
    }
    wpLog("\(tag) rc=\(rc) outWid=\(outWid) cid=\(cid)")
    let wid = outWid
    guard wid != 0 else { return }

    CATransaction.begin()
    CATransaction.setDisableActions(true)
    let cs = CGDisplayCopyColorSpace(CGMainDisplayID())
    ctx.perform(NSSelectorFromString("setColorSpace:"), with: cs)
    ctx.perform(NSSelectorFromString("setLayer:"), with: layer)
    layer.anchorPoint = .zero
    layer.bounds = CGRect(x: 0, y: 0, width: frame.width, height: frame.height)
    let txn = sym("SLSTransactionCreate", TxnCreate.self)(cid)
    let key = "kCGSWindowTitle" as NSString
    let val = "Offscreen Wallpaper Window" as NSString
    sym("SLSTransactionSetWindowProperty", TxnProp.self)(txn, wid,
        Unmanaged.passUnretained(key).toOpaque(), Unmanaged.passUnretained(val).toOpaque())
    sym("SLSTransactionSetWindowResolution", TxnRes.self)(txn, wid, 1.0)
    sym("SLSTransactionOrderWindow", TxnOrder.self)(txn, wid, 1, 0)
    sym("SLSTransactionSetWindowLevel", TxnLevel.self)(txn, wid, level)
    sym("SLSTransactionCommitUsingMethod", TxnCommit.self)(txn, 3)
    CATransaction.commit()
    wpLog("\(tag) committed wid=\(wid) level=\(level)")
}

@_cdecl("wpinject_start")
public func wpinject_start() {
    Thread.detachNewThread {
        Thread.sleep(forTimeInterval: 8)
        wpLog("inject v5 start pid=\(ProcessInfo.processInfo.processIdentifier)")
        let frame = CGRect(x: 0, y: 0, width: 1920, height: 1080)
        DispatchQueue.main.async {
            if false { // NSWindow creation hangs in GG (native and Dock-injected)
                let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1920, height: 1080),
                                 styleMask: [.borderless], backing: .buffered, defer: false)
                w.level = NSWindow.Level(rawValue: 1000)
                w.backgroundColor = .red
                let v = NSView(frame: NSRect(x: 0, y: 0, width: 1920, height: 1080))
                v.wantsLayer = true
                v.layer?.backgroundColor = CGColor(red: 1, green: 0, blue: 0, alpha: 1)
                w.contentView = v
                w.orderFrontRegardless()
                gWin = w
                wpLog("NSWindow shown number=\(w.windowNumber)")
                return
            }
            let red = CALayer()
            red.backgroundColor = CGColor(red: 1, green: 0, blue: 0, alpha: 1)
            red.isOpaque = true
            hostWA(layer: red, frame: frame, level: 1000, tag: "red")
        }
        let handle = dlopen("/System/Library/PrivateFrameworks/Wallpaper.framework/Wallpaper", RTLD_NOW)
        wpLog("dlopen: \(handle != nil)")
        guard let display = UUID(uuidString: "1D76E89C-7A28-32B8-8C8B-DA61AFA7F650") else { return }
        _ = mgrMetadata(0)
        let mgrPad = Pad()
        let manager = mgrPad.mgrInit()
        mgrPad.makeMainDisplay(display)
        do { try mgrPad.makeFirstSpace(space: "", display: display) } catch {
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
                hostWA(layer: layer, frame: frame,
                       level: Int32(CGWindowLevelForKey(.desktopWindow) - 2), tag: "wallpaper")
                try? await Task.sleep(nanoseconds: 3_600_000_000_000)
                _ = assertion
                _ = manager
            } catch {
                wpLog("DisplayAssertion threw: \(error)")
            }
        }
    }
}
