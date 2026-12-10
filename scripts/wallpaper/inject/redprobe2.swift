import Foundation
import AppKit
import QuartzCore
import IOSurface
#if canImport(Darwin)
import Darwin
#endif

func log(_ s: String) { print(s); fflush(stdout) }
var opt: [String: String] = [:]
for a in CommandLine.arguments.dropFirst() {
    let p = a.split(separator: "=", maxSplits: 1)
    if p.count == 2 { opt[String(p[0])] = String(p[1]) }
}
func oi(_ k: String, _ d: Int) -> Int { Int(opt[k] ?? "") ?? d }

final class Delegate: NSObject, NSApplicationDelegate {
    var ctxs: [NSObject] = []
    var layers: [CALayer] = []
    var wid: Int32 = 0

    func solid(_ frame: CGRect, _ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> CALayer {
        let l = CALayer()
        l.backgroundColor = CGColor(red: r, green: g, blue: b, alpha: 1)
        l.isOpaque = true
        l.anchorPoint = .zero
        l.bounds = frame
        l.position = .zero
        return l
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        log("didFinishLaunching opt=\(opt)")
        let frame = CGRect(x: 0, y: 0, width: 1920, height: 1080)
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
        func makeCtx() -> NSObject {
            let c = ctxClass.perform(NSSelectorFromString("remoteContext"))!.takeUnretainedValue() as! NSObject
            ctxs.append(c)
            return c
        }
        let ctx = makeCtx()
        log("cid=\(cid) ctx=\(ctx) contextId=\(String(describing: ctx.value(forKey: "contextId")))")

        var root: CALayer
        if oi("host", 0) == 1 {
            // root blue in ctx, CALayerHost sublayer hosting ctx2 red
            root = solid(frame, 0, 0, 1)
            let ctx2 = makeCtx()
            ctx2.perform(NSSelectorFromString("setLayer:"), with: solid(frame, 1, 0, 0))
            let hostClass = NSClassFromString("CALayerHost") as! NSObject.Type
            let h = hostClass.perform(NSSelectorFromString("alloc"))!.takeUnretainedValue() as! NSObject
            _ = h.perform(NSSelectorFromString("init"))
            h.setValue(ctx2.value(forKey: "contextId"), forKey: "contextId")
            let hl = h as! CALayer
            hl.anchorPoint = .zero
            hl.bounds = frame
            hl.position = .zero
            root.addSublayer(hl)
            layers.append(hl)
            log("host sublayer ctx2 contextId=\(String(describing: ctx2.value(forKey: "contextId")))")
        } else if oi("iosurface", 0) == 1 {
            root = solid(frame, 0, 0, 1)
            let props: [IOSurfacePropertyKey: Any] = [
                .width: 1920, .height: 1080, .bytesPerElement: 4,
                .pixelFormat: UInt32(0x42475241) // 'BGRA'
            ]
            if let surf = IOSurface(properties: props) {
                surf.lock(options: [], seed: nil)
                let base = surf.baseAddress
                let bpr = surf.bytesPerRow
                for y in 0..<1080 {
                    let row = base.advanced(by: y * bpr)
                    for x in 0..<1920 {
                        let p = row.advanced(by: x * 4)
                        p.storeBytes(of: UInt8(0), toByteOffset: 0, as: UInt8.self)
                        p.storeBytes(of: UInt8(0), toByteOffset: 1, as: UInt8.self)
                        p.storeBytes(of: UInt8(255), toByteOffset: 2, as: UInt8.self)
                        p.storeBytes(of: UInt8(255), toByteOffset: 3, as: UInt8.self)
                    }
                }
                surf.unlock(options: [], seed: nil)
                root.contents = surf
                root.contentsGravity = .resize
                log("iosurface contents set")
            } else {
                log("iosurface create failed")
            }
        } else {
            root = solid(frame, 1, 0, 0)
        }
        layers.append(root)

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
        log("rc=\(rc) outWid=\(outWid)")
        wid = outWid
        guard wid != 0 else { return }

        if oi("secure", 0) == 1 {
            ctx.setValue(NSNumber(value: true), forKey: "secure")
            log("ctx secure=\(String(describing: ctx.value(forKey: "secure")))")
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let cs = CGDisplayCopyColorSpace(CGMainDisplayID())
        ctx.perform(NSSelectorFromString("setColorSpace:"), with: cs)
        ctx.perform(NSSelectorFromString("setLayer:"), with: root)
        let txn = sym("SLSTransactionCreate", TxnCreate.self)(cid)
        let key = "kCGSWindowTitle" as NSString
        let val = "Offscreen Wallpaper Window" as NSString
        sym("SLSTransactionSetWindowProperty", TxnProp.self)(txn, wid,
            Unmanaged.passUnretained(key).toOpaque(), Unmanaged.passUnretained(val).toOpaque())
        sym("SLSTransactionSetWindowResolution", TxnRes.self)(txn, wid, 1.0)
        sym("SLSTransactionOrderWindow", TxnOrder.self)(txn, wid, 1, 0)
        sym("SLSTransactionSetWindowLevel", TxnLevel.self)(txn, wid, Int32(oi("level", 1000)))
        sym("SLSTransactionCommitUsingMethod", TxnCommit.self)(txn, 3)
        CATransaction.commit()
        log("committed wid=\(wid)")
        if oi("orderabove", 0) == 1 {
            _ = ctx.perform(NSSelectorFromString("orderAbove:"), with: NSNumber(value: 0))
            log("orderAbove 0 done")
        }
        CATransaction.flush()
        log("flushed commitId=\(String(describing: ctx.value(forKey: "commitId")))")
        let r = ctx.perform(NSSelectorFromString("waitForRenderingWithTimeout:"), with: NSNumber(value: 2.0))
        log("waitForRendering -> \(String(describing: r))")
        // periodic mutate to force commits
        var n = 0
        Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { _ in
            n += 1
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            root.backgroundColor = CGColor(red: n % 2 == 0 ? 1 : 0, green: n % 2 == 0 ? 0 : 1, blue: 0, alpha: 1)
            CATransaction.commit()
            CATransaction.flush()
            log("mutate \(n) commitId=\(String(describing: ctx.value(forKey: "commitId")))")
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = Delegate()
app.delegate = delegate
app.run()
