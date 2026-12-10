import Foundation
import AppKit
import QuartzCore
import Metal
#if canImport(Darwin)
import Darwin
#endif

func log(_ s: String) { print(s); fflush(stdout) }

// args: key=value
var opt: [String: String] = [:]
for a in CommandLine.arguments.dropFirst() {
    let p = a.split(separator: "=", maxSplits: 1)
    if p.count == 2 { opt[String(p[0])] = String(p[1]) }
}
func oi(_ k: String, _ d: Int) -> Int { Int(opt[k] ?? "") ?? d }
func od(_ k: String, _ d: Double) -> Double { Double(opt[k] ?? "") ?? d }

final class Delegate: NSObject, NSApplicationDelegate {
    var ctx: NSObject?
    var wid: Int32 = 0
    var layer: CALayer?
    var win: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        log("didFinishLaunching opt=\(opt)")
        let frame = CGRect(x: 0, y: 0, width: od("w", 1920), height: od("h", 1080))
        let red = CALayer()
        red.backgroundColor = CGColor(red: 1, green: 0, blue: 0, alpha: 1)
        red.isOpaque = true
        if oi("contents", 0) == 1 {
            let cs = CGColorSpaceCreateDeviceRGB()
            let cg = CGContext(data: nil, width: 64, height: 64, bitsPerComponent: 8,
                               bytesPerRow: 0, space: cs,
                               bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            cg.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
            cg.fill(CGRect(x: 0, y: 0, width: 64, height: 64))
            red.contents = cg.makeImage()
            red.contentsGravity = .resize
            log("contents image set")
        }
        if oi("plugin", 0) > 0 {
            let root = CALayer()
            root.backgroundColor = CGColor(red: 0, green: 0, blue: 1, alpha: 1)
            let pc = NSClassFromString("CAPluginLayer") as! NSObject.Type
            let pl = pc.perform(NSSelectorFromString("layer"))!.takeUnretainedValue() as! CALayer
            pl.frame = frame
            pl.setValue("com.apple.WindowServer.CGSWindow", forKey: "pluginType")
            pl.setValue(NSNumber(value: oi("plugin", 0)), forKey: "pluginId")
            pl.setValue("resizeAspect", forKey: "pluginGravity")
            pl.setValue(NSNumber(value: 8), forKey: "pluginFlags")
            root.addSublayer(pl)
            layer = root
            show(layer: root, frame: frame)
            return
        }
        if oi("sublayer", 0) == 1 {
            let root = CALayer()
            red.frame = frame
            root.addSublayer(red)
            layer = root
            show(layer: root, frame: frame)
            return
        }
        layer = red
        show(layer: red, frame: frame)
    }

    func show(layer: CALayer, frame: CGRect) {
        if oi("dock", 0) == 1 { showDock(layer: layer, frame: frame); return }
        if oi("wa", 0) == 1 { showWA(layer: layer, frame: frame); return }
        if oi("nswin", 0) == 1 {
            log("nswin creating")
            let w = NSWindow(contentRect: frame, styleMask: [.borderless],
                             backing: .buffered, defer: false)
            w.level = NSWindow.Level(rawValue: oi("level", 1000))
            w.isOpaque = true
            w.backgroundColor = .red
            w.hasShadow = false
            w.ignoresMouseEvents = true
            w.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
            let v = NSView(frame: frame)
            v.wantsLayer = true
            layer.frame = frame
            v.layer?.addSublayer(layer)
            w.contentView = v
            win = w
            log("nswin orderFrontRegardless wid=\(w.windowNumber)")
            w.orderFrontRegardless()
            log("nswin ordered visible=\(w.isVisible) wid=\(w.windowNumber)")
            return
        }
        let sky = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW)
        log("skylight dlopen: \(sky != nil)")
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
        typealias NewRegion = @convention(c) (UnsafePointer<CGRect>, UnsafeMutablePointer<UnsafeMutableRawPointer?>) -> Int32
        typealias SetProp = @convention(c) (Int32, Int32, UnsafeRawPointer, UnsafeRawPointer) -> Int32

        let cid = sym("CGSMainConnectionID", (@convention(c) () -> Int32).self)()
        log("cid=\(cid)")
        let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
        let ctxSel = opt["ctx"] ?? "remoteContext"
        let ctx = ctxClass.perform(NSSelectorFromString(ctxSel))!.takeUnretainedValue() as! NSObject
        self.ctx = ctx
        log("ctx=\(ctx) sel=\(ctxSel)")
        if oi("colorspace", 0) == 1 {
            let cs = CGColorSpace(name: CGColorSpace.sRGB)!
            ctx.perform(NSSelectorFromString("setColorSpace:"), with: cs)
            log("ctx colorSpace set sRGB")
        }
        layer.anchorPoint = .zero
        layer.bounds = frame
        layer.position = .zero
        layer.contentsScale = CGFloat(od("scale", 1.0))
        ctx.perform(NSSelectorFromString("setLayer:"), with: layer)
        log("ctx layer set")

        var shape: UnsafeMutableRawPointer? = nil
        var rect = frame
        let r1 = sym("CGSNewRegionWithRect", NewRegion.self)(&rect, &shape)
        log("shape rc=\(r1)")
        var opaque: UnsafeMutableRawPointer? = nil
        if oi("opaque", 1) == 1 {
            var nanRect = CGRect(x: CGFloat.nan, y: CGFloat.nan, width: CGFloat.nan, height: CGFloat.nan)
            let r2 = sym("CGSNewRegionWithRect", NewRegion.self)(&nanRect, &opaque)
            log("opaque rc=\(r2)")
        } else if oi("opaque", 1) == 2 {
            var r = frame
            let r2 = sym("CGSNewRegionWithRect", NewRegion.self)(&r, &opaque)
            log("opaque=frame rc=\(r2)")
        }

        var tags: [UInt32] = [0x00019400, 0x80040040]
        if let t = opt["tags"] {
            tags = t.split(separator: ",").map { UInt32($0, radix: 16) ?? 0 }
        }
        let tagSize = UInt32(oi("tagsize", 2))
        var outWid: Int32 = 0
        let rc = tags.withUnsafeBufferPointer { buf in
            sym("SLSNewWindowWithOpaqueShapeAndContext", NewWin.self)(
                cid, Int32(oi("type", 5)), Float(od("x", 0)), Float(od("y", 0)),
                shape, opaque, Int32(oi("arg7", 0)), buf.baseAddress!, tagSize, &outWid,
                Unmanaged.passUnretained(ctx).toOpaque())
        }
        log("rc=\(rc) outWid=\(outWid)")
        let wid = outWid
        self.wid = wid
        guard wid != 0 else { log("no window"); return }

        if oi("prop", 0) == 1, let p = dlsym(sky, "SLSSetWindowProperty") {
            let setProp = unsafeBitCast(p, to: SetProp.self)
            let key = "kCGSWindowTitle" as NSString
            let val = "redprobe" as NSString
            let prc = setProp(cid, wid, Unmanaged.passUnretained(key).toOpaque(),
                              Unmanaged.passUnretained(val).toOpaque())
            log("setprop title rc=\(prc)")
        }

        let txn = sym("SLSTransactionCreate", TxnCreate.self)(cid)
        sym("SLSTransactionSetWindowResolution", TxnRes.self)(txn, wid, od("res", 1.0))
        sym("SLSTransactionOrderWindow", TxnOrder.self)(txn, wid, Int32(oi("order", 1)), Int32(oi("rel", 0)))
        sym("SLSTransactionSetWindowLevel", TxnLevel.self)(txn, wid, Int32(oi("level", 1000)))
        sym("SLSTransactionCommitUsingMethod", TxnCommit.self)(txn, Int32(oi("commit", 3)))
        log("transaction committed wid=\(wid)")
    }

    func showWA(layer: CALayer, frame: CGRect) {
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
        let ctx: NSObject
        if oi("listctx", 0) == 1 {
            var count: UInt32 = 0
            if let methods = class_copyMethodList(ctxClass, &count) {
                for i in 0..<Int(count) {
                    log("ctxmethod \(NSStringFromSelector(method_getName(methods[i])))")
                }
                free(methods)
            }
            var mcount: UInt32 = 0
            if let methods = class_copyMethodList(object_getClass(ctxClass), &mcount) {
                for i in 0..<Int(mcount) {
                    log("ctxclassmethod \(NSStringFromSelector(method_getName(methods[i])))")
                }
                free(methods)
            }
        }
        if oi("ctxopt", 0) == 1 {
            typealias CtxOptFn = @convention(c) (AnyClass, Selector, AnyObject?) -> Unmanaged<NSObject>
            let sel = NSSelectorFromString("remoteContextWithOptions:")
            let imp = ctxClass.method(for: sel)!
            let opts: NSDictionary = ["displayId": NSNumber(value: CGMainDisplayID())]
            ctx = unsafeBitCast(imp, to: CtxOptFn.self)(ctxClass, sel, opts).takeUnretainedValue()
        } else if oi("cgsctx", 0) == 1 {
            typealias CtxFn = @convention(c) (AnyClass, Selector, Int32, AnyObject?) -> Unmanaged<NSObject>
            let sel = NSSelectorFromString("contextWithCGSConnection:options:")
            let imp = ctxClass.method(for: sel)!
            ctx = unsafeBitCast(imp, to: CtxFn.self)(ctxClass, sel, cid, nil).takeUnretainedValue()
        } else if oi("localctx", 0) == 1 {
            ctx = ctxClass.perform(NSSelectorFromString("localContext"))!.takeUnretainedValue() as! NSObject
        } else {
            ctx = ctxClass.perform(NSSelectorFromString("remoteContext"))!.takeUnretainedValue() as! NSObject
        }
        self.ctx = ctx
        log("wa cid=\(cid) ctx=\(ctx)")

        var shape: UnsafeMutableRawPointer? = nil
        var rect = frame
        _ = sym("CGSNewRegionWithRect", NewRegion.self)(&rect, &shape)
        var opaque: UnsafeMutableRawPointer? = nil
        if oi("opaque", 1) == 2 {
            var r = frame
            _ = sym("CGSNewRegionWithRect", NewRegion.self)(&r, &opaque)
        } else if oi("opaque", 1) == 1 {
            var nanRect = CGRect(x: CGFloat.nan, y: CGFloat.nan, width: CGFloat.nan, height: CGFloat.nan)
            _ = sym("CGSNewRegionWithRect", NewRegion.self)(&nanRect, &opaque)
        }

        var tags: [UInt32] = [0x00019400, 0x80040040]
        if let t = opt["tags"] { tags = t.split(separator: ",").map { UInt32($0, radix: 16) ?? 0 } }
        var outWid: Int32 = 0
        let rc = tags.withUnsafeBufferPointer { buf in
            sym("SLSNewWindowWithOpaqueShapeAndContext", NewWin.self)(
                cid, Int32(oi("type", 5)), 0, 0, shape, opaque, 0, buf.baseAddress!, UInt32(oi("tagsize", 64)), &outWid,
                Unmanaged.passUnretained(ctx).toOpaque())
        }
        log("wa rc=\(rc) outWid=\(outWid)")
        let wid = outWid
        self.wid = wid
        guard wid != 0 else { return }

        if oi("ctxdisplay", 0) == 1 {
            ctx.setValue(NSNumber(value: CGMainDisplayID()), forKey: "displayNumber")
            log("ctx displayNumber set")
        }
        if oi("ctxlevel", 0) == 1 {
            ctx.setValue(NSNumber(value: 1000), forKey: "level")
            log("ctx level set")
        }
        if oi("ctxgpu", 0) == 1 {
            let dev = MTLCreateSystemDefaultDevice()
            log("metal device=\(String(describing: dev)) registryID=\(dev?.registryID ?? 0)")
            if let dev = dev {
                ctx.setValue(NSNumber(value: dev.registryID), forKey: "GPURegistryID")
            }
        }
        if oi("ctxmask", 0) != 0 {
            ctx.setValue(NSNumber(value: oi("ctxmask", 0)), forKey: "displayMask")
            log("ctx displayMask set \(oi("ctxmask", 0))")
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let cs = CGDisplayCopyColorSpace(CGMainDisplayID())
        log("displayColorSpace=\(String(describing: cs)) mainDisplay=\(CGMainDisplayID())")
        if oi("nocs", 0) == 0 {
            ctx.perform(NSSelectorFromString("setColorSpace:"), with: cs)
        }
        if oi("srgb", 0) == 1 {
            ctx.perform(NSSelectorFromString("setColorSpace:"), with: CGColorSpace(name: CGColorSpace.sRGB)!)
        }
        ctx.perform(NSSelectorFromString("setLayer:"), with: layer)
        layer.anchorPoint = .zero
        layer.bounds = CGRect(x: 0, y: 0, width: frame.width, height: frame.height)
        let txn = sym("SLSTransactionCreate", TxnCreate.self)(cid)
        let key = "kCGSWindowTitle" as NSString
        let val = "Offscreen Wallpaper Window" as NSString
        sym("SLSTransactionSetWindowProperty", TxnProp.self)(txn, wid,
            Unmanaged.passUnretained(key).toOpaque(), Unmanaged.passUnretained(val).toOpaque())
        let scale = NSScreen.main?.backingScaleFactor ?? 1.0
        sym("SLSTransactionSetWindowResolution", TxnRes.self)(txn, wid, Double(scale))
        sym("SLSTransactionOrderWindow", TxnOrder.self)(txn, wid, 1, 0)
        if oi("space", 0) == 1 {
            typealias GetSpace = @convention(c) (Int32) -> UInt64
            typealias AddSpace = @convention(c) (UnsafeMutableRawPointer, Int32, UInt64) -> Void
            let sp = sym("CGSGetActiveSpace", GetSpace.self)(cid)
            log("activeSpace=\(sp)")
            sym("SLSTransactionAddWindowToSpace", AddSpace.self)(txn, wid, sp)
            log("added to space")
        }
        let level = CGWindowLevelForKey(.desktopWindow) - 2
        log("wa scale=\(scale) level=\(level)")
        sym("SLSTransactionSetWindowLevel", TxnLevel.self)(txn, wid, Int32(oi("level", Int(level))))
        sym("SLSTransactionCommitUsingMethod", TxnCommit.self)(txn, Int32(oi("commit", 3)))
        CATransaction.commit()
        log("wa transaction committed wid=\(wid)")
        if oi("mutate", 0) == 1 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                CATransaction.begin()
                CATransaction.setDisableActions(true)
                layer.backgroundColor = CGColor(red: 0, green: 1, blue: 0, alpha: 1)
                CATransaction.commit()
                log("mutated to green")
            }
        }
        if oi("needsdisplay", 0) == 1 {
            layer.setNeedsDisplay()
            layer.displayIfNeeded()
            log("needsDisplay done")
        }
        if oi("flush", 0) == 1 {
            log("flushing")
            CATransaction.flush()
            log("flushed")
        }
        if oi("wait", 0) == 1 {
            let r = ctx.perform(NSSelectorFromString("waitForRenderingWithTimeout:"), with: NSNumber(value: 2.0))
            log("waitForRendering -> \(String(describing: r))")
        }
        if oi("inspect", 0) == 1 {
            typealias RegBounds = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutablePointer<CGRect>) -> Int32
            typealias RegEmpty = @convention(c) (UnsafeMutableRawPointer?) -> Bool
            var rb = CGRect.zero
            let rrc = sym("CGSGetRegionBounds", RegBounds.self)(shape, &rb)
            log("shape bounds rc=\(rrc) rect=\(rb) empty=\(sym("CGSRegionIsEmpty", RegEmpty.self)(shape))")
            var ob = CGRect.zero
            let orc = sym("CGSGetRegionBounds", RegBounds.self)(opaque, &ob)
            log("opaque bounds rc=\(orc) rect=\(ob) empty=\(sym("CGSRegionIsEmpty", RegEmpty.self)(opaque))")
            typealias GetInt = @convention(c) (Int32, Int32, UnsafeMutablePointer<Int32>) -> Int32
            typealias GetFloat = @convention(c) (Int32, Int32, UnsafeMutablePointer<Float>) -> Int32
            typealias GetBool = @convention(c) (Int32, Int32, UnsafeMutablePointer<Bool>) -> Int32
            typealias GetRect = @convention(c) (Int32, Int32, UnsafeMutablePointer<CGRect>) -> Int32
            typealias GetTags = @convention(c) (Int32, Int32, UnsafeMutablePointer<UInt32>, Int32) -> Int32
            var iv: Int32 = -999
            log("level rc=\(sym("SLSGetWindowLevel", GetInt.self)(cid, wid, &iv)) val=\(iv)")
            var fv: Float = -999
            log("alpha rc=\(sym("SLSGetWindowAlpha", GetFloat.self)(cid, wid, &fv)) val=\(fv)")
            var bv = false
            log("orderedIn rc=\(sym("SLSWindowIsOrderedIn", GetBool.self)(cid, wid, &bv)) val=\(bv)")
            var wr = CGRect.zero
            log("bounds rc=\(sym("SLSGetWindowBounds", GetRect.self)(cid, wid, &wr)) rect=\(wr)")
            var tg: [UInt32] = [0, 0, 0, 0]
            let trc = tg.withUnsafeMutableBufferPointer { sym("SLSGetWindowTags", GetTags.self)(cid, wid, $0.baseAddress!, 64) }
            log("tags rc=\(trc) val=\(tg.map { String($0, radix: 16) })")
            var ov = false
            log("opacity rc=\(sym("SLSGetWindowOpacity", GetBool.self)(cid, wid, &ov)) val=\(ov)")
            typealias CopySpaces = @convention(c) (Int32, Int32, UnsafeRawPointer) -> UnsafeRawPointer?
            let wins = [NSNumber(value: wid)] as NSArray
            if let sp = sym("SLSCopySpacesForWindows", CopySpaces.self)(cid, 7, Unmanaged.passUnretained(wins).toOpaque()) {
                let arr = Unmanaged<NSArray>.fromOpaque(sp).takeRetainedValue()
                log("spaces=\(arr)")
            } else { log("spaces nil") }
        }
        if oi("directorder", 0) == 1 {
            typealias Order = @convention(c) (Int32, Int32, Int32, Int32) -> Int32
            log("direct SLSOrderWindow rc=\(sym("SLSOrderWindow", Order.self)(cid, wid, 1, 0))")
        }
        log("ctx layer=\(String(describing: ctx.value(forKey: "layer"))) layer bounds=\(layer.bounds) frame=\(layer.frame) bg=\(String(describing: layer.backgroundColor)) opaque=\(layer.isOpaque) hidden=\(layer.isHidden) opacity=\(layer.opacity)")
        log("ctx contextId=\(ctx.value(forKey: "contextId") ?? "?") level=\(ctx.value(forKey: "level") ?? "?") displayId=\(ctx.value(forKey: "displayId") ?? "?") valid=\(ctx.value(forKey: "valid") ?? "?") displayMask=\(ctx.value(forKey: "displayMask") ?? "?") displayNumber=\(ctx.value(forKey: "displayNumber") ?? "?") gpuRegistryID=\(ctx.value(forKey: "GPURegistryID") ?? "?") options=\(ctx.value(forKey: "options") ?? "?") contentsFormat=\(ctx.value(forKey: "contentsFormat") ?? "?")")
    }

    func showDock(layer: CALayer, frame: CGRect) {
        let sky = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW)
        func sym<T>(_ n: String, _ t: T.Type) -> T { unsafeBitCast(dlsym(sky, n)!, to: t) }
        typealias NewWin = @convention(c) (Int32, Int32, Float, Float,
            UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, Int32,
            UnsafePointer<UInt32>, UInt32, UnsafeMutablePointer<Int32>,
            UnsafeMutableRawPointer) -> Int32
        typealias NewRegion = @convention(c) (UnsafePointer<CGRect>, UnsafeMutablePointer<UnsafeMutableRawPointer?>) -> Int32
        typealias SetLevel = @convention(c) (Int32, Int32, Int32) -> Int32
        typealias SetProp = @convention(c) (Int32, Int32, UnsafeRawPointer, UnsafeRawPointer) -> Int32
        typealias Order = @convention(c) (Int32, Int32, Int32, Int32) -> Int32

        let cid = sym("CGSMainConnectionID", (@convention(c) () -> Int32).self)()
        let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
        typealias CtxFn = @convention(c) (AnyClass, Selector, Int32, AnyObject?) -> Unmanaged<NSObject>
        let sel = NSSelectorFromString("contextWithCGSConnection:options:")
        let imp = ctxClass.method(for: sel)!
        let ctx = unsafeBitCast(imp, to: CtxFn.self)(ctxClass, sel, cid, nil).takeUnretainedValue()
        self.ctx = ctx
        log("dock cid=\(cid) ctx=\(ctx)")

        var shape: UnsafeMutableRawPointer? = nil
        var rect = frame
        _ = sym("CGSNewRegionWithRect", NewRegion.self)(&rect, &shape)
        var opaque: UnsafeMutableRawPointer? = nil
        var nanRect = CGRect(x: CGFloat.nan, y: CGFloat.nan, width: CGFloat.nan, height: CGFloat.nan)
        _ = sym("CGSNewRegionWithRect", NewRegion.self)(&nanRect, &opaque)

        var tags: [UInt32] = [0x00019400, 0x80040040]
        if oi("mask", 1) == 1 { tags = [tags[0] | 0x80000000, tags[1] | 0x10080000] }
        if let t = opt["tags"] { tags = t.split(separator: ",").map { UInt32($0, radix: 16) ?? 0 } }
        var outWid: Int32 = 0
        let rc = tags.withUnsafeBufferPointer { buf in
            sym("SLSNewWindowWithOpaqueShapeAndContext", NewWin.self)(
                cid, 5, 0, 0, shape, opaque, 0, buf.baseAddress!, 64, &outWid,
                Unmanaged.passUnretained(ctx).toOpaque())
        }
        log("dock rc=\(rc) outWid=\(outWid) tags=\(tags.map { String($0, radix: 16) })")
        let wid = outWid
        self.wid = wid
        guard wid != 0 else { return }
        log("setLevel rc=\(sym("CGSSetWindowLevel", SetLevel.self)(cid, wid, Int32(oi("level", 1000))))")
        let key = "CaptureOnlyEventRegion" as NSString
        let val = NSNumber(value: true)
        log("setProp rc=\(sym("CGSSetWindowProperty", SetProp.self)(cid, wid, Unmanaged.passUnretained(key).toOpaque(), Unmanaged.passUnretained(val).toOpaque()))")
        CATransaction.begin()
        ctx.perform(NSSelectorFromString("setLayer:"), with: layer)
        layer.anchorPoint = .zero
        layer.bounds = CGRect(x: 0, y: 0, width: frame.width, height: frame.height)
        let cs = CGDisplayCopyColorSpace(CGMainDisplayID())
        ctx.perform(NSSelectorFromString("setColorSpace:"), with: cs)
        CATransaction.commit()
        log("dock hosting committed")
        if oi("order", 1) == 1 {
            log("CGSOrderWindow rc=\(sym("CGSOrderWindow", Order.self)(cid, wid, 1, 0))")
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = Delegate()
app.delegate = delegate
app.run()
