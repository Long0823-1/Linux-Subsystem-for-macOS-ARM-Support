import Foundation
import AppKit
import QuartzCore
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
    var ctx: NSObject?
    var win: NSWindow?
    var host: CALayer?

    func redLayer(_ frame: CGRect) -> CALayer {
        let l = CALayer()
        l.backgroundColor = CGColor(red: 1, green: 0, blue: 0, alpha: 1)
        l.isOpaque = true
        l.anchorPoint = .zero
        l.bounds = frame
        l.position = .zero
        return l
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let mode = opt["mode"] ?? "nswin"
        log("didFinishLaunching mode=\(mode) opt=\(opt)")
        let frame = CGRect(x: 0, y: 0, width: 800, height: 600)
        switch mode {
        case "nswin", "host", "sublayer":
            log("nswin creating")
            let w = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 800, height: 600),
                             styleMask: [.borderless], backing: .buffered, defer: false)
            w.level = NSWindow.Level(rawValue: oi("level", 1000))
            w.isOpaque = true
            w.backgroundColor = .blue
            w.hasShadow = false
            let v = NSView(frame: frame)
            v.wantsLayer = true
            v.layer?.backgroundColor = CGColor(red: 0, green: 0, blue: 1, alpha: 1)
            w.contentView = v
            win = w
            if mode == "sublayer" {
                v.layer?.addSublayer(redLayer(frame))
                log("red sublayer added")
            } else if mode == "host" {
                let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
                let c = ctxClass.perform(NSSelectorFromString("remoteContext"))!.takeUnretainedValue() as! NSObject
                ctx = c
                c.perform(NSSelectorFromString("setLayer:"), with: redLayer(frame))
                let cid = c.value(forKey: "contextId")
                log("remote ctx=\(c) contextId=\(String(describing: cid)) valid=\(String(describing: c.value(forKey: "valid")))")
                let hostClass = NSClassFromString("CALayerHost") as! NSObject.Type
                let h = hostClass.perform(NSSelectorFromString("alloc"))!.takeUnretainedValue() as! NSObject
                _ = h.perform(NSSelectorFromString("init"))
                h.setValue(cid, forKey: "contextId")
                let hl = h as! CALayer
                hl.anchorPoint = .zero
                hl.bounds = frame
                hl.position = .zero
                host = hl
                v.layer?.addSublayer(hl)
                log("layerhost added contextId=\(String(describing: h.value(forKey: "contextId")))")
            }
            log("nswin orderFrontRegardless wid=\(w.windowNumber)")
            w.orderFrontRegardless()
            log("nswin ordered visible=\(w.isVisible) wid=\(w.windowNumber)")
            CATransaction.flush()
            log("flushed")
        case "allctx":
            let ctxClass = NSClassFromString("CAContext") as! NSObject.Type
            let all = ctxClass.perform(NSSelectorFromString("allContexts"))!.takeUnretainedValue()
            log("allContexts=\(all)")
        default:
            log("unknown mode")
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = Delegate()
app.delegate = delegate
app.run()
