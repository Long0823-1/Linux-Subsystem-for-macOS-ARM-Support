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

func log(_ s: String) {
    print(s)
    fflush(stdout)
}

let args = CommandLine.arguments
var display: UUID
if args.count >= 2, let u = UUID(uuidString: args[1]) {
    display = u
} else if let cf = CGDisplayCreateUUIDFromDisplayID(CGMainDisplayID()) {
    display = UUID(uuidString: CFUUIDCreateString(nil, cf.takeRetainedValue()) as String)!
} else {
    print("usage: wphelper [displayUUID]"); exit(2)
}

final class Delegate: NSObject, NSApplicationDelegate {
    var window: NSWindow?
    var manager: AnyObject?
    var mgrPad: Pad?

    func applicationDidFinishLaunching(_ notification: Notification) {
        log("didFinishLaunching")
        let handle = dlopen("/System/Library/PrivateFrameworks/Wallpaper.framework/Wallpaper", RTLD_NOW)
        log("dlopen: \(handle != nil)")

        let frame = CGDisplayBounds(CGMainDisplayID())
        _ = mgrMetadata(0)
        let pad = Pad()
        mgrPad = pad
        let mgr = pad.mgrInit()
        manager = mgr
        log("manager init done")
        pad.makeMainDisplay(display)
        log("makeMainDisplay done")
        do {
            try pad.makeFirstSpace(space: "", display: display)
            log("makeFirstSpace ok")
        } catch {
            log("makeFirstSpace threw: \(error)")
        }

        let meta = daMetadata(0)
        let daSelf = unsafeBitCast(meta, to: Pad.self)
        Task { @MainActor in
            do {
                let assertion = try await daSelf.daAlloc(display: display, spaceName: "")
                log("DisplayAssertion created")
                let base = Unmanaged.passUnretained(assertion).toOpaque()
                let layerPtr = UnsafeMutableRawPointer(bitPattern: base.load(fromByteOffset: 56, as: UInt.self))!
                let layer = Unmanaged<CALayer>.fromOpaque(layerPtr).takeUnretainedValue()
                log("layer: \(layer)")
                showWallpaper(layer: layer, frame: frame)
                try? await Task.sleep(nanoseconds: 3_600_000_000_000)
                _ = assertion
            } catch {
                log("DisplayAssertion threw: \(error)")
            }
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = Delegate()
app.delegate = delegate
app.run()

func showWallpaper(layer: CALayer, frame: CGRect) {
    let sky = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW)
    log("skylight dlopen: \(sky != nil)")
    func sym<T>(_ n: String, _ t: T.Type) -> T {
        unsafeBitCast(dlsym(sky, n)!, to: t)
    }
    typealias NewWin = @convention(c) (Int32, Int32, Float, Float,
        UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, Int32,
        UnsafePointer<UInt32>, UInt32, UnsafeMutablePointer<Int32>,
        UnsafeMutableRawPointer) -> Int32
    typealias TxnCreate = @convention(c) (Int32) -> UnsafeMutableRawPointer
    typealias TxnOrder = @convention(c) (UnsafeMutableRawPointer, Int32, Int32, Int32) -> Void
    typealias TxnLevel = @convention(c) (UnsafeMutableRawPointer, Int32, Int32) -> Void
    typealias TxnRes = @convention(c) (UnsafeMutableRawPointer, Int32, Double) -> Void
    typealias TxnCommit = @convention(c) (UnsafeMutableRawPointer, Int32) -> Void
    typealias NewRegion = @convention(c) (UnsafePointer<CGRect>, UnsafeMutablePointer<UnsafeMutableRawPointer?>) -> Int32

    let cid = sym("CGSMainConnectionID", (@convention(c) () -> Int32).self)()
    log("cid=\(cid)")
    let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
    let ctx = ctxClass.perform(NSSelectorFromString("remoteContext"))!.takeUnretainedValue() as! NSObject
    log("ctx=\(ctx)")
    layer.anchorPoint = .zero
    layer.bounds = frame
    ctx.perform(NSSelectorFromString("setLayer:"), with: layer)
    log("ctx layer set")

    var shape: UnsafeMutableRawPointer? = nil
    var rect = frame
    let r1 = sym("CGSNewRegionWithRect", NewRegion.self)(&rect, &shape)
    log("shape region rc=\(r1) ptr=\(String(describing: shape))")
    var opaque: UnsafeMutableRawPointer? = nil
    var nanRect = CGRect(x: CGFloat.nan, y: CGFloat.nan, width: CGFloat.nan, height: CGFloat.nan)
    let r2 = sym("CGSNewRegionWithRect", NewRegion.self)(&nanRect, &opaque)
    log("opaque region rc=\(r2) ptr=\(String(describing: opaque))")

    var tags: [UInt32] = [0x00019400, 0x80040040]
    var outWid: Int32 = 0
    let rc = tags.withUnsafeBufferPointer { buf in
        sym("SLSNewWindowWithOpaqueShapeAndContext", NewWin.self)(
            cid, 5, 0, 0, shape, opaque, 0, buf.baseAddress!, 64, &outWid,
            Unmanaged.passUnretained(ctx).toOpaque())
    }
    log("rc=\(rc) outWid=\(outWid)")
    let wid = outWid
    let txn = sym("SLSTransactionCreate", TxnCreate.self)(cid)
    sym("SLSTransactionSetWindowResolution", TxnRes.self)(txn, wid, 1.0)
    sym("SLSTransactionOrderWindow", TxnOrder.self)(txn, wid, 1, 0)
    sym("SLSTransactionSetWindowLevel", TxnLevel.self)(txn, wid, -2147483624)
    sym("SLSTransactionCommitUsingMethod", TxnCommit.self)(txn, 3)
    log("transaction committed")
    gCtx = ctx
    gWid = wid
}

var gCtx: NSObject? = nil
var gWid: Int32 = 0
