// Benchmark 001 procedural picture generator (CoreGraphics, no dependencies, deterministic: no randomness
// except the seeded RNG below). Writes PNG stills and H.264 clips (via ffmpeg, raw frames on a pipe).
//
//   swiftc -O gen_media.swift -o gen_media
//   gen_media portrait   OUT.png INDEX(0-3)
//   gen_media plate      OUT.png NAME            (sunset_wide | sunset_tall | scarf_swoosh | matte_sun | matte_diag)
//   gen_media clip       OUT.mp4 NAME [TRACK.json]   (street_run | coast_dash | stairs_climb | waves | tram | kite)
//
// Frame size 1920x1080 at 30 fps. Look: paper-cut cards with white borders and soft contact shadows on warm paper
// (the "paper-popup" palette set 1, see art-direction.json). The runner's per-frame bounding box (body and limbs,
// without the scarf) is written to TRACK.json as ground truth for reframing evaluation.
import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
import CoreText

let W = 1920, H = 1080, FPS = 30

struct RNG {
    var s: UInt64
    init(_ seed: UInt64) { s = seed &* 2862933555777941757 &+ 3037000493 }
    mutating func next() -> Double {
        s = s &* 6364136223846793005 &+ 1442695040888963407
        return Double((s >> 33) & 0xFFFFFF) / Double(0x1000000)
    }
    mutating func range(_ a: Double, _ b: Double) -> Double { a + (b - a) * next() }
}

func hex(_ h: String, _ a: CGFloat = 1) -> CGColor {
    var v: UInt64 = 0
    Scanner(string: String(h.dropFirst())).scanHexInt64(&v)
    return CGColor(srgbRed: CGFloat((v >> 16) & 255) / 255, green: CGFloat((v >> 8) & 255) / 255,
                   blue: CGFloat(v & 255) / 255, alpha: a)
}
let GROUND = "#F7E9EE", INK = "#3A2330", PLUM = "#B04A86", GREEN = "#2E8C77", MUTED = "#8F7482", RED = "#C2452D"
let LAND = "#E6D69F", WATER = "#76B7C6", SUN = "#FFD75E", CREAM = "#FBF6EC", NAVY = "#2F4A6B", PEACH = "#F4C7A8"

func makeCtx(_ w: Int, _ h: Int) -> CGContext {
    let c = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                      bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
    c.translateBy(x: 0, y: CGFloat(h)); c.scaleBy(x: 1, y: -1)   // y down
    c.setLineJoin(.round); c.setLineCap(.round)
    return c
}

func fill(_ c: CGContext, _ p: CGPath, _ col: CGColor) { c.setFillColor(col); c.addPath(p); c.fillPath() }
func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double, r: Double = 0) -> CGPath {
    let rr = CGRect(x: x, y: y, width: w, height: h)
    return r > 0 ? CGPath(roundedRect: rr, cornerWidth: min(r, w / 2), cornerHeight: min(r, h / 2), transform: nil)
                 : CGPath(rect: rr, transform: nil)
}
func circle(_ x: Double, _ y: Double, _ r: Double) -> CGPath { CGPath(ellipseIn: CGRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r), transform: nil) }
func poly(_ pts: [(Double, Double)]) -> CGPath {
    let p = CGMutablePath(); p.move(to: CGPoint(x: pts[0].0, y: pts[0].1))
    for q in pts.dropFirst() { p.addLine(to: CGPoint(x: q.0, y: q.1)) }
    p.closeSubpath(); return p
}
/// a cut-paper card: soft contact shadow, white border, fill
func card(_ c: CGContext, _ p: CGPath, _ col: String, border: Double = 5, shadow: Bool = true) {
    if shadow {
        c.saveGState(); c.translateBy(x: 3, y: 6)
        c.setStrokeColor(hex("#000000", 0.18)); c.setLineWidth(CGFloat(border * 2)); c.addPath(p); c.strokePath()
        c.restoreGState()
    }
    c.setStrokeColor(hex(CREAM)); c.setLineWidth(CGFloat(border * 2)); c.addPath(p); c.strokePath()
    fill(c, p, hex(col))
}
func limb(_ c: CGContext, _ a: (Double, Double), _ b: (Double, Double), _ w: Double, _ col: String) {
    let p = CGMutablePath(); p.move(to: CGPoint(x: a.0, y: a.1)); p.addLine(to: CGPoint(x: b.0, y: b.1))
    c.setStrokeColor(hex(CREAM)); c.setLineWidth(CGFloat(w + 8)); c.addPath(p); c.strokePath()
    c.setStrokeColor(hex(col)); c.setLineWidth(CGFloat(w)); c.addPath(p); c.strokePath()
}
func vgradient(_ c: CGContext, _ top: String, _ bottom: String, _ y0: Double, _ y1: Double, w: Int = W) {
    let g = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: [hex(top), hex(bottom)] as CFArray, locations: [0, 1])!
    c.saveGState(); c.clip(to: CGRect(x: 0, y: y0, width: Double(w), height: y1 - y0))
    c.drawLinearGradient(g, start: CGPoint(x: 0, y: y0), end: CGPoint(x: 0, y: y1), options: []); c.restoreGState()
}
func ease(_ t: Double) -> Double { let x = max(0, min(1, t)); return x * x * (3 - 2 * x) }
func lerp(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }

// ---- paper grain and lamp vignette, built once, drawn over every frame ----
func overlayImage(_ w: Int, _ h: Int) -> CGImage {
    let c = makeCtx(w, h); var r = RNG(87)
    for _ in 0..<Int(Double(w * h) / 450) {
        let x = r.range(0, Double(w)), y = r.range(0, Double(h)), s = r.range(0.6, 1.8)
        c.setFillColor(hex(r.next() < 0.5 ? "#FFFFFF" : "#5A3A28", 0.07)); c.fillEllipse(in: CGRect(x: x, y: y, width: s, height: s))
    }
    // risograph halftone hint: faint dot lattice in the lower third
    for gy in stride(from: Double(h) * 0.7, to: Double(h), by: 14) {
        for gx in stride(from: 0.0, to: Double(w), by: 14) {
            c.setFillColor(hex(PLUM, 0.05)); c.fillEllipse(in: CGRect(x: gx, y: gy, width: 3, height: 3))
        }
    }
    let g = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: [hex("#3B2618", 0), hex("#3B2618", 0.32)] as CFArray, locations: [0.55, 1])!
    c.drawRadialGradient(g, startCenter: CGPoint(x: Double(w) / 2, y: Double(h) / 2), startRadius: 0,
                         endCenter: CGPoint(x: Double(w) / 2, y: Double(h) / 2), endRadius: Double(max(w, h)) * 0.75, options: [])
    return c.makeImage()!
}
func finish(_ c: CGContext, _ ov: CGImage, _ w: Int = W, _ h: Int = H) {
    c.saveGState(); c.translateBy(x: 0, y: CGFloat(h)); c.scaleBy(x: 1, y: -1)
    c.draw(ov, in: CGRect(x: 0, y: 0, width: w, height: h)); c.restoreGState()
}

func writePNG(_ c: CGContext, _ path: String) {
    let img = c.makeImage()!
    let url = URL(fileURLWithPath: path) as CFURL
    let d = CGImageDestinationCreateWithURL(url, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(d, img, nil); CGImageDestinationFinalize(d)
}

// ---- ffmpeg pipe ----
final class Encoder {
    let proc = Process(); let pipe = Pipe()
    init(_ out: String, w: Int = W, h: Int = H) {
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        proc.arguments = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", "\(w)x\(h)",
                          "-r", "\(FPS)", "-i", "-", "-an", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                          "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-x264-params", "threads=1",
                          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                          "-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1", "-movflags", "+faststart", out]
        proc.standardInput = pipe; try! proc.run()
    }
    func write(_ c: CGContext) {
        let n = c.bytesPerRow * c.height
        pipe.fileHandleForWriting.write(Data(bytes: c.data!, count: n))
    }
    func close() { try? pipe.fileHandleForWriting.close(); proc.waitUntilExit() }
}

// ---- characters ----
struct Person { let name: String; let skin: String; let hair: String; let shirt: String; let back: String; let style: Int }
let PEOPLE = [
    Person(name: "Ana",  skin: "#E7B48F", hair: "#3A2330", shirt: "#2E8C77", back: "#F2C6D9", style: 0),   // bun
    Person(name: "Beto", skin: "#A8714C", hair: "#2A1A12", shirt: "#B04A86", back: "#BFE1D6", style: 1),   // cap
    Person(name: "Chen", skin: "#F0CBA4", hair: "#1E1E28", shirt: "#2F4A6B", back: "#F8DFA6", style: 2),   // glasses, short
    Person(name: "Dara", skin: "#6E4631", hair: "#221512", shirt: "#E08A3C", back: "#CFE0F2", style: 3),   // curls
]

func drawHead(_ c: CGContext, _ p: Person, cx: Double, cy: Double, r: Double, dir: Double = 0) {
    // hair behind
    if p.style == 3 { for i in 0..<9 { let a = Double(i) / 9 * 2 * Double.pi; card(c, circle(cx + cos(a) * r * 0.95, cy - r * 0.1 + sin(a) * r * 0.95, r * 0.42), p.hair, border: r * 0.04, shadow: false) } }
    if p.style == 0 { card(c, circle(cx, cy - r * 1.25, r * 0.42), p.hair, border: r * 0.04, shadow: false) }
    card(c, circle(cx, cy, r), p.skin, border: r * 0.05, shadow: false)
    switch p.style {
    case 0: fill(c, poly([(cx - r, cy - r * 0.1), (cx - r * 0.8, cy - r * 0.8), (cx, cy - r * 1.02), (cx + r * 0.8, cy - r * 0.8), (cx + r, cy - r * 0.1), (cx + r * 0.5, cy - r * 0.5), (cx - r * 0.5, cy - r * 0.5)]), hex(p.hair))
    case 1: fill(c, poly([(cx - r * 1.02, cy - r * 0.25), (cx - r * 0.7, cy - r * 0.9), (cx + r * 0.7, cy - r * 0.9), (cx + r * 1.02, cy - r * 0.25)]), hex(RED)); fill(c, rect(cx - r * 0.2 + (dir >= 0 ? r * 0.7 : -r * 1.4), cy - r * 0.35, r * 0.8, r * 0.15, r: r * 0.07), hex(RED))
    case 2: fill(c, poly([(cx - r, cy - r * 0.05), (cx - r * 0.9, cy - r * 0.75), (cx, cy - r * 1.05), (cx + r * 0.9, cy - r * 0.75), (cx + r, cy - r * 0.05), (cx + r * 0.6, cy - r * 0.55), (cx - r * 0.6, cy - r * 0.6)]), hex(p.hair))
    default: fill(c, poly([(cx - r * 0.9, cy - r * 0.2), (cx - r * 0.7, cy - r * 0.85), (cx + r * 0.7, cy - r * 0.85), (cx + r * 0.9, cy - r * 0.2), (cx + r * 0.4, cy - r * 0.55), (cx - r * 0.4, cy - r * 0.55)]), hex(p.hair))
    }
    // face
    c.setFillColor(hex(INK))
    c.fillEllipse(in: CGRect(x: cx - r * 0.42 - r * 0.07, y: cy - r * 0.05, width: r * 0.14, height: r * 0.2))
    c.fillEllipse(in: CGRect(x: cx + r * 0.42 - r * 0.07, y: cy - r * 0.05, width: r * 0.14, height: r * 0.2))
    c.setStrokeColor(hex(INK)); c.setLineWidth(CGFloat(r * 0.06))
    let sm = CGMutablePath(); sm.addArc(center: CGPoint(x: cx, y: cy + r * 0.28), radius: r * 0.3, startAngle: 0.35, endAngle: Double.pi - 0.35, clockwise: false)
    c.addPath(sm); c.strokePath()
    c.setFillColor(hex("#E8707A", 0.45)); c.fillEllipse(in: CGRect(x: cx - r * 0.78, y: cy + r * 0.12, width: r * 0.28, height: r * 0.18)); c.fillEllipse(in: CGRect(x: cx + r * 0.5, y: cy + r * 0.12, width: r * 0.28, height: r * 0.18))
    if p.style == 2 {
        c.setStrokeColor(hex(INK)); c.setLineWidth(CGFloat(r * 0.07))
        c.strokeEllipse(in: CGRect(x: cx - r * 0.75, y: cy - r * 0.2, width: r * 0.6, height: r * 0.5)); c.strokeEllipse(in: CGRect(x: cx + r * 0.15, y: cy - r * 0.2, width: r * 0.6, height: r * 0.5))
        c.move(to: CGPoint(x: cx - r * 0.15, y: cy + r * 0.0)); c.addLine(to: CGPoint(x: cx + r * 0.15, y: cy + r * 0.0)); c.strokePath()
    }
}

func portrait(_ out: String, _ idx: Int) {
    let w = 1024, h = 1280; let c = makeCtx(w, h); let p = PEOPLE[idx]
    fill(c, rect(0, 0, Double(w), Double(h)), hex(GROUND))
    // backdrop paper panel with torn-ish polygon edge, seeded
    var r = RNG(UInt64(100 + idx)); var pts: [(Double, Double)] = []
    for i in 0...20 { pts.append((60 + Double(i) * 45, 70 + r.range(-10, 10))) }
    for i in 0...25 { pts.append((964 + r.range(-8, 8), 70 + Double(i) * 46)) }
    for i in 0...20 { pts.append((964 - Double(i) * 45, 1220 + r.range(-10, 10))) }
    for i in 0...25 { pts.append((60 + r.range(-8, 8), 1220 - Double(i) * 46)) }
    card(c, poly(pts), p.back, border: 8)
    // riso-style offset second ink
    c.setFillColor(hex(p.shirt, 0.18)); c.fillEllipse(in: CGRect(x: 120, y: 160, width: 600, height: 600))
    // shoulders and body
    card(c, CGPath(roundedRect: CGRect(x: 170, y: 800, width: 684, height: 520), cornerWidth: 260, cornerHeight: 260, transform: nil), p.shirt, border: 9)
    card(c, rect(430, 700, 164, 170, r: 40), p.skin, border: 7, shadow: false)
    drawHead(c, p, cx: 512, cy: 560, r: 235)
    if idx == 0 { // the red scarf belongs to Ana first
        card(c, CGPath(roundedRect: CGRect(x: 330, y: 800, width: 364, height: 90), cornerWidth: 44, cornerHeight: 44, transform: nil), RED, border: 7)
        card(c, rect(580, 860, 90, 300, r: 24), RED, border: 7)
    }
    finish(c, overlayImage(w, h), w, h)
    writePNG(c, out)
}

// ---- runner ----
struct Box { var x: Double, y: Double, w: Double, h: Double }
@discardableResult
func runner(_ c: CGContext, p: Person, cx: Double, gy: Double, h: Double, phase: Double, dir: Double, t: Double, scarf: Bool = true) -> Box {
    let bob = abs(sin(phase)) * h * 0.035
    let hip = (cx, gy - h * 0.40 - bob), neck = (cx + dir * h * 0.06, gy - h * 0.70 - bob)
    func leg(_ ph: Double) -> ((Double, Double), (Double, Double)) {
        let a1 = sin(ph) * 0.85, k = hip.0 + dir * sin(a1) * h * 0.2, ky = hip.1 + cos(a1) * h * 0.2
        let a2 = a1 - max(0, -cos(ph)) * 1.0 - 0.15, f = (k + dir * sin(a2) * h * 0.2, ky + cos(a2) * h * 0.2)
        return ((k, ky), (min(f.0, f.0), min(f.1, gy)))
    }
    let L1 = leg(phase), L2 = leg(phase + Double.pi)
    limb(c, hip, L2.0, h * 0.075, INK); limb(c, L2.0, L2.1, h * 0.065, INK)
    // back arm
    let sh = (neck.0, neck.1 + h * 0.04)
    func arm(_ ph: Double) -> ((Double, Double), (Double, Double)) {
        let a = -sin(ph) * 0.9, e = (sh.0 + dir * sin(a) * h * 0.14, sh.1 + cos(a) * h * 0.14)
        let a2 = a + 1.2, hnd = (e.0 + dir * sin(a2) * h * 0.13, e.1 + cos(a2) * h * 0.13)
        return (e, hnd)
    }
    let A2 = arm(phase + Double.pi)
    limb(c, sh, A2.0, h * 0.06, p.skin); limb(c, A2.0, A2.1, h * 0.055, p.skin)
    // torso
    let tor = CGMutablePath()
    tor.addPath(CGPath(roundedRect: CGRect(x: neck.0 - h * 0.11, y: neck.1, width: h * 0.22, height: h * 0.34), cornerWidth: h * 0.07, cornerHeight: h * 0.07, transform: nil), transform: CGAffineTransform(translationX: dir * h * 0.02, y: 0))
    card(c, tor, p.shirt, border: h * 0.012)
    limb(c, hip, L1.0, h * 0.08, INK); limb(c, L1.0, L1.1, h * 0.07, INK)
    let A1 = arm(phase)
    limb(c, sh, A1.0, h * 0.065, p.skin); limb(c, A1.0, A1.1, h * 0.06, p.skin)
    drawHead(c, p, cx: neck.0 + dir * h * 0.02, cy: neck.1 - h * 0.115, r: h * 0.115, dir: dir)
    // scarf: trailing ribbon with travelling wave
    if scarf {
    let sp = CGMutablePath(); sp.move(to: CGPoint(x: neck.0, y: neck.1 + h * 0.02))
    for i in 1...14 {
        let s = Double(i) / 14
        sp.addLine(to: CGPoint(x: neck.0 - dir * s * h * 0.62, y: neck.1 + h * 0.02 + sin(s * 7 - t * 11) * h * 0.05 * s + s * h * 0.03))
    }
    c.setStrokeColor(hex(CREAM)); c.setLineWidth(CGFloat(h * 0.065 + 7)); c.addPath(sp); c.strokePath()
    c.setStrokeColor(hex(RED)); c.setLineWidth(CGFloat(h * 0.065)); c.addPath(sp); c.strokePath()
    }
    let top = gy - h * 0.70 - bob - h * 0.23
    return Box(x: cx - h * 0.26, y: top, w: h * 0.52, h: gy - top)
}

// ---- backgrounds ----
func houses(_ c: CGContext, seed: UInt64, scroll: Double, baseY: Double, hMin: Double, hMax: Double, cols: [String], span: Double) {
    var r = RNG(seed); var x = -200.0
    while x < span {
        let w = r.range(180, 300), hh = r.range(hMin, hMax), col = cols[Int(r.range(0, Double(cols.count)))]
        let sx = x - scroll.truncatingRemainder(dividingBy: span)
        for off in [0.0, span] {
            let px = sx + off
            if px > -400 && px < Double(W) + 100 {
                card(c, poly([(px, baseY), (px, baseY - hh), (px + w / 2, baseY - hh - 60), (px + w, baseY - hh), (px + w, baseY)]), col, border: 4)
                var wy = baseY - hh + 30
                while wy < baseY - 70 { for k in 0..<2 { card(c, rect(px + 36 + Double(k) * (w - 110), wy, 44, 56, r: 20), NAVY, border: 3, shadow: false) }; wy += 100 }
            }
        }
        x += w + r.range(10, 40)
    }
}
func cloud(_ c: CGContext, _ x: Double, _ y: Double, _ s: Double) {
    card(c, circle(x, y, 40 * s), CREAM, border: 0, shadow: false); card(c, circle(x + 50 * s, y + 8 * s, 32 * s), CREAM, border: 0, shadow: false)
    card(c, circle(x - 48 * s, y + 10 * s, 30 * s), CREAM, border: 0, shadow: false)
}

func sceneStreet(_ c: CGContext, _ t: Double, _ ov: CGImage) -> Box {
    vgradient(c, "#F8D7C0", "#FBF0DC", 0, 760)
    fill(c, circle(1500, 230, 95), hex(SUN))
    let cam = t * 260
    cloud(c, 400 - cam * 0.05, 170, 1.4); cloud(c, 1200 - cam * 0.05, 120, 1.0)
    card(c, poly([(0, 640), (260, 470), (520, 600), (800, 430), (1100, 590), (1400, 450), (1700, 600), (1920, 500), (1920, 700), (0, 700)]), "#C9B7D6", border: 4, shadow: false)
    houses(c, seed: 11, scroll: cam * 0.45, baseY: 760, hMin: 220, hMax: 380, cols: [PEACH, "#F2D98C", "#EBA9A0", "#BFE1D6"], span: 3600)
    card(c, rect(-20, 760, Double(W) + 40, 340), "#D9C9A3", border: 6)          // street
    for i in -2..<12 { card(c, rect(Double(i) * 220 - (cam * 1.0).truncatingRemainder(dividingBy: 220), 930, 120, 18, r: 6), CREAM, border: 0, shadow: false) }
    card(c, rect(-20, 1010, Double(W) + 40, 90), GREEN, border: 5)
    let u = ease(t / 6.0)
    let cx = lerp(0.12, 0.88, u) * Double(W)
    return runner(c, p: PEOPLE[0], cx: cx, gy: 960, h: 430, phase: t * 2 * Double.pi * 2.4, dir: 1, t: t)
}
func sceneCoast(_ c: CGContext, _ t: Double, _ ov: CGImage) -> Box {
    vgradient(c, "#F6B8A0", "#FBE3B8", 0, 640)
    fill(c, circle(520, 420, 150), hex(SUN))
    fill(c, rect(0, 560, Double(W), 520), hex(WATER))
    for i in 0..<7 { // wave lines
        let y = 600 + Double(i) * 36
        let p = CGMutablePath(); p.move(to: CGPoint(x: 0, y: y))
        for x in stride(from: 0.0, through: Double(W), by: 24) { p.addLine(to: CGPoint(x: x, y: y + sin(x / 70 + t * 2 + Double(i)) * 6)) }
        c.setStrokeColor(hex("#FFFFFF", 0.35)); c.setLineWidth(4); c.addPath(p); c.strokePath()
    }
    let cam = t * 150  // world drifts right as the runner heads left
    // lighthouse
    let lx = 1500 + cam * 0.3
    card(c, poly([(lx, 640), (lx + 70, 640), (lx + 56, 420), (lx + 14, 420)]), CREAM, border: 4)
    card(c, rect(lx + 8, 380, 54, 44, r: 8), RED, border: 4); card(c, poly([(lx + 4, 380), (lx + 66, 380), (lx + 35, 340)]), INK, border: 3)
    card(c, poly([(0, 760), (400, 720), (900, 740), (1400, 700), (1920, 730), (1920, 1100), (0, 1100)]), LAND, border: 6)
    for i in 0..<14 { let gx = (Double(i) * 190 + cam * 1.0).truncatingRemainder(dividingBy: Double(W) + 200) - 100; card(c, poly([(gx, 1040), (gx + 18, 960), (gx + 36, 1040)]), GREEN, border: 3, shadow: false) }
    card(c, rect(-20, 1010, Double(W) + 40, 90), "#A8C78A", border: 5)
    let u = ease(t / 6.0)
    let cx = lerp(0.90, 0.15, u) * Double(W)
    return runner(c, p: PEOPLE[1], cx: cx, gy: 985, h: 370, phase: t * 2 * Double.pi * 2.6, dir: -1, t: t)
}
func sceneStairs(_ c: CGContext, _ t: Double, _ ov: CGImage) -> Box {
    vgradient(c, "#CFE0F2", "#FBF0DC", 0, 700)
    fill(c, circle(1650, 170, 80), hex(SUN))
    // tiled terraces
    let cols = [PEACH, "#BFE1D6", "#F2D98C", "#EBA9A0", "#C9B7D6"]
    for i in 0..<5 { card(c, rect(Double(i) * 420 - 40, 250 + Double(i % 2) * 70, 400, 760), cols[i], border: 5)
        for gy in stride(from: 300.0 + Double(i % 2) * 70, to: 960, by: 120) { for gx in stride(from: Double(i) * 420 + 20, to: Double(i) * 420 + 340, by: 110) { card(c, rect(gx, gy, 56, 70, r: 26), i % 2 == 0 ? NAVY : "#FFFFFF", border: 3, shadow: false) } } }
    // staircase rising left to right
    let steps = 14
    for s in 0..<steps {
        let x0 = 40 + Double(s) * 130, y0 = 1010 - Double(s) * 38
        card(c, rect(x0, y0, 170, 130, r: 4), s % 2 == 0 ? "#D9C9A3" : "#E6D69F", border: 4)
    }
    let u = ease(t / 6.0)
    let cx = lerp(0.10, 0.88, u) * Double(W)
    let stepIdx = (cx - 40) / 130
    let gy = 1010 - stepIdx * 38 + 6
    let hgt = lerp(400, 270, u)
    return runner(c, p: PEOPLE[2], cx: cx, gy: gy, h: hgt, phase: t * 2 * Double.pi * 2.2, dir: 1, t: t)
}

// ---- collage clips (no subject-tracking requirement) ----
func sceneWaves(_ c: CGContext, _ t: Double, _ ov: CGImage) {
    vgradient(c, "#F9C9A6", "#FBE3B8", 0, 560)
    fill(c, circle(960, 520 - t * 18, 130), hex(SUN))
    let cols = ["#9BCBD6", WATER, "#4F96AE", "#2F6F8C"]
    for i in 0..<4 {
        let by = 560 + Double(i) * 130
        let p = CGMutablePath(); p.move(to: CGPoint(x: 0, y: 1080)); p.addLine(to: CGPoint(x: 0, y: by))
        for x in stride(from: 0.0, through: Double(W), by: 16) { p.addLine(to: CGPoint(x: x, y: by + sin(x / (120 + Double(i) * 30) + t * (1.6 + Double(i) * 0.4) * (i % 2 == 0 ? 1 : -1)) * (14 + Double(i) * 6))) }
        p.addLine(to: CGPoint(x: Double(W), y: 1080)); p.closeSubpath()
        card(c, p, cols[i], border: 4)
    }
    let bx = lerp(-200, 2100, t / 5.0), by = 700 + sin(t * 3) * 14
    card(c, poly([(bx, by), (bx + 220, by), (bx + 180, by + 50), (bx + 40, by + 50)]), RED, border: 4)
    card(c, poly([(bx + 100, by - 6), (bx + 100, by - 170), (bx + 190, by - 20)]), CREAM, border: 4)
}
func sceneTram(_ c: CGContext, _ t: Double, _ ov: CGImage) {
    vgradient(c, "#CFE0F2", "#FBF0DC", 0, 700)
    card(c, poly([(0, 700), (300, 480), (700, 640), (1100, 450), (1500, 620), (1920, 500), (1920, 760), (0, 760)]), "#C9B7D6", border: 4, shadow: false)
    houses(c, seed: 31, scroll: t * 120, baseY: 800, hMin: 200, hMax: 330, cols: [PEACH, "#F2D98C", "#BFE1D6", "#EBA9A0"], span: 3000)
    card(c, rect(-20, 800, Double(W) + 40, 300), "#D9C9A3", border: 6)
    card(c, rect(-20, 930, Double(W) + 40, 14), INK, border: 0, shadow: false)
    let x = lerp(-700, 2200, t / 5.0)
    card(c, rect(x, 640, 560, 270, r: 36), "#F2C230", border: 6)
    for k in 0..<4 { card(c, rect(x + 40 + Double(k) * 125, 680, 95, 90, r: 14), "#CFE0F2", border: 3, shadow: false) }
    card(c, rect(x, 800, 560, 18, r: 4), RED, border: 0, shadow: false)
    for wx in [x + 90, x + 440] { card(c, circle(wx, 925, 38), INK, border: 4); c.setStrokeColor(hex(CREAM)); c.setLineWidth(6); let a = t * 8; c.move(to: CGPoint(x: wx, y: 925)); c.addLine(to: CGPoint(x: wx + cos(a) * 30, y: 925 + sin(a) * 30)); c.strokePath() }
    c.setStrokeColor(hex(INK)); c.setLineWidth(3); c.move(to: CGPoint(x: 0, y: 540)); c.addLine(to: CGPoint(x: Double(W), y: 540)); c.strokePath()
    c.move(to: CGPoint(x: x + 280, y: 640)); c.addLine(to: CGPoint(x: x + 330, y: 540)); c.strokePath()
}
func sceneKite(_ c: CGContext, _ t: Double, _ ov: CGImage) {
    vgradient(c, "#9ED0E6", "#FBF0DC", 0, 800)
    cloud(c, lerp(300, 1500, t / 5), 200, 1.6)
    card(c, poly([(0, 900), (500, 760), (1100, 860), (1700, 740), (1920, 800), (1920, 1100), (0, 1100)]), GREEN, border: 6)
    let kx = lerp(300, 1500, ease(t / 5)), ky = 330 + sin(t * 2.2) * 70
    let tilt = sin(t * 2.2) * 0.25
    c.saveGState(); c.translateBy(x: kx, y: ky); c.rotate(by: tilt)
    let tail = CGMutablePath(); tail.move(to: CGPoint(x: 0, y: 150))
    for i in 1...12 { let s = Double(i) / 12; tail.addLine(to: CGPoint(x: sin(s * 8 - t * 6) * 40 * s, y: 150 + s * 340)) }
    c.setStrokeColor(hex(RED)); c.setLineWidth(10); c.addPath(tail); c.strokePath()
    card(c, poly([(0, -150), (110, 0), (0, 150), (-110, 0)]), PLUM, border: 5)
    fill(c, poly([(0, -150), (110, 0), (0, 0)]), hex("#F2C230")); fill(c, poly([(0, 150), (-110, 0), (0, 0)]), hex(GREEN))
    c.restoreGState()
    c.setStrokeColor(hex(INK, 0.6)); c.setLineWidth(2); c.move(to: CGPoint(x: kx, y: ky)); c.addLine(to: CGPoint(x: 330, y: 930)); c.strokePath()
    // a small figure at the line's end
    runner(c, p: PEOPLE[3], cx: 330, gy: 960, h: 200, phase: 0.8, dir: 1, t: t)
}

func clip(_ out: String, _ name: String, _ trackPath: String?) {
    let ov = overlayImage(W, H); let enc = Encoder(out); let c = makeCtx(W, H)
    let frames = (name == "waves" || name == "tram" || name == "kite") ? 5 * FPS : 6 * FPS
    var track: [[String: Any]] = []
    for f in 0..<frames {
        let t = Double(f) / Double(FPS)
        fill(c, rect(0, 0, Double(W), Double(H)), hex(GROUND))
        var b: Box? = nil
        switch name {
        case "street_run": b = sceneStreet(c, t, ov)
        case "coast_dash": b = sceneCoast(c, t, ov)
        case "stairs_climb": b = sceneStairs(c, t, ov)
        case "waves": sceneWaves(c, t, ov)
        case "tram": sceneTram(c, t, ov)
        case "kite": sceneKite(c, t, ov)
        default: fatalError("unknown clip \(name)")
        }
        finish(c, ov)
        enc.write(c)
        if let b = b { track.append(["frame": f, "t": (t * 1000).rounded() / 1000, "x": Int(b.x.rounded()), "y": Int(b.y.rounded()), "w": Int(b.w.rounded()), "h": Int(b.h.rounded())]) }
    }
    enc.close()
    if let tp = trackPath, !track.isEmpty {
        let obj: [String: Any] = ["clip": name, "width": W, "height": H, "fps": FPS, "frames": frames,
                                  "bbox": "px, top-left origin: runner body and limbs, scarf excluded", "track": track]
        let d = try! JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])
        try! d.write(to: URL(fileURLWithPath: tp))
    }
}

func plate(_ out: String, _ name: String) {
    switch name {
    case "sunset_wide", "sunset_tall":
        let tall = name == "sunset_tall"; let w = tall ? 1080 : 1920, h = tall ? 1920 : 1080
        let c = makeCtx(w, h); let hz = tall ? 1250.0 : 640.0
        vgradient(c, "#F2A07B", "#FBE3B8", 0, hz, w: w)
        fill(c, circle(Double(w) / 2, hz - (tall ? 330 : 110), tall ? 300 : 210), hex(SUN))
        for i in 0..<3 { fill(c, circle(Double(w) / 2, hz - (tall ? 330 : 110), (tall ? 300 : 210) + Double(i + 1) * 46), hex("#FFD75E", 0.14)) }
        let cols = ["#9BCBD6", WATER, "#4F96AE", "#2F6F8C"]
        for i in 0..<4 {
            let by = hz + Double(i) * (tall ? 140 : 100)
            let p = CGMutablePath(); p.move(to: CGPoint(x: 0, y: Double(h))); p.addLine(to: CGPoint(x: 0, y: by))
            for x in stride(from: 0.0, through: Double(w), by: 16) { p.addLine(to: CGPoint(x: x, y: by + sin(x / 140 + Double(i)) * 12)) }
            p.addLine(to: CGPoint(x: Double(w), y: Double(h))); p.closeSubpath(); card(c, p, cols[i], border: 4)
        }
        // cliff with four small figures on it and the red scarf on a post
        let cliff = tall ? poly([(0, 1500), (260, 1380), (700, 1420), (1080, 1330), (1080, 1920), (0, 1920)])
                         : poly([(0, 800), (300, 740), (800, 770), (1100, 740), (1100, 1080), (0, 1080)])
        card(c, cliff, LAND, border: 6)
        let baseX = tall ? 280.0 : 360.0, gy = tall ? 1500.0 : 800.0, hh = tall ? 300.0 : 190.0
        for (i, p) in PEOPLE.enumerated() { runner(c, p: p, cx: baseX + Double(i) * (tall ? 150 : 120), gy: gy + Double(i % 2) * 14, h: hh - Double(i % 2) * 14, phase: 0.6 + Double(i) * 0.3, dir: 1, t: 0.4 * Double(i), scarf: false) }
        let px = tall ? 860.0 : 1000.0, py = tall ? 1420.0 : 770.0
        card(c, rect(px, py - 250, 14, 260, r: 6), INK, border: 3)
        let sc = CGMutablePath(); sc.move(to: CGPoint(x: px + 7, y: py - 240))
        for i in 1...12 { let s = Double(i) / 12; sc.addLine(to: CGPoint(x: px + 7 + s * 190, y: py - 240 + sin(s * 6) * 22 * s + s * 40)) }
        c.setStrokeColor(hex(CREAM)); c.setLineWidth(40); c.addPath(sc); c.strokePath(); c.setStrokeColor(hex(RED)); c.setLineWidth(30); c.addPath(sc); c.strokePath()
        finish(c, overlayImage(w, h), w, h); writePNG(c, out)
    case "paper_ground":
        let c = makeCtx(1920, 1920); fill(c, rect(0, 0, 1920, 1920), hex(GROUND)); finish(c, overlayImage(1920, 1920), 1920, 1920); writePNG(c, out)
    case "scarf_swoosh":
        let c = makeCtx(W, H)
        let sc = CGMutablePath(); sc.move(to: CGPoint(x: -40, y: 880))
        for i in 1...60 { let s = Double(i) / 60; sc.addLine(to: CGPoint(x: -40 + s * 2000, y: 880 - s * 700 + sin(s * 9) * 120 * (1 - s * 0.3))) }
        c.setStrokeColor(hex(CREAM)); c.setLineWidth(96); c.addPath(sc); c.strokePath(); c.setStrokeColor(hex(RED)); c.setLineWidth(80); c.addPath(sc); c.strokePath()
        writePNG(c, out)   // transparent background
    case "matte_sun", "matte_diag":
        let c = makeCtx(W, H); fill(c, rect(0, 0, Double(W), Double(H)), hex("#000000"))
        if name == "matte_sun" { fill(c, circle(Double(W) / 2, Double(H) / 2, 420), hex("#FFFFFF")) }
        else { fill(c, poly([(0, 0), (1500, 0), (900, 1080), (0, 1080)]), hex("#FFFFFF")) }
        writePNG(c, out)
    default: fatalError("unknown plate \(name)")
    }
}

func drawText(_ c: CGContext, _ s: String, _ x: Double, _ y: Double, _ size: Double, _ col: CGColor) -> Double {
    let font = CTFontCreateWithName("Charter" as CFString, CGFloat(size), nil)
    let attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(kCTFontAttributeName as String): font, NSAttributedString.Key(kCTForegroundColorAttributeName as String): col]
    let line = CTLineCreateWithAttributedString(NSAttributedString(string: s, attributes: attrs))
    let wd = CTLineGetTypographicBounds(line, nil, nil, nil)
    c.saveGState(); c.textMatrix = CGAffineTransform(scaleX: 1, y: -1); c.textPosition = CGPoint(x: x, y: y); CTLineDraw(line, c); c.restoreGState()
    return wd
}

/// Natural Earth land (rings of [lon,lat]) drawn as a paper-cut map base with the attribution burned in.
func basemap(_ out: String, _ w: Int, _ h: Int, _ lon0: Double, _ lon1: Double, _ lat0: Double, _ lat1: Double, _ ringsPath: String) {
    let c = makeCtx(w, h)
    let rings = try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: ringsPath))) as! [[[Double]]]
    func pt(_ r: [Double]) -> CGPoint { CGPoint(x: (r[0] - lon0) / (lon1 - lon0) * Double(w), y: (lat1 - r[1]) / (lat1 - lat0) * Double(h)) }
    fill(c, rect(0, 0, Double(w), Double(h)), hex("#BFDDE3"))
    var rg = RNG(5)
    for _ in 0..<60 { let x = rg.range(0, Double(w)), y = rg.range(0, Double(h)); c.setStrokeColor(hex("#FFFFFF", 0.35)); c.setLineWidth(3)
        c.move(to: CGPoint(x: x, y: y)); c.addQuadCurve(to: CGPoint(x: x + 36, y: y), control: CGPoint(x: x + 18, y: y - 9)); c.strokePath() }
    for g in stride(from: ceil(lon0 * 4) / 4, through: lon1, by: 0.25) { let x = (g - lon0) / (lon1 - lon0) * Double(w); c.setStrokeColor(hex("#FFFFFF", 0.22)); c.setLineWidth(2); c.move(to: CGPoint(x: x, y: 0)); c.addLine(to: CGPoint(x: x, y: Double(h))); c.strokePath() }
    for g in stride(from: ceil(lat0 * 4) / 4, through: lat1, by: 0.25) { let y = (lat1 - g) / (lat1 - lat0) * Double(h); c.setStrokeColor(hex("#FFFFFF", 0.22)); c.setLineWidth(2); c.move(to: CGPoint(x: 0, y: y)); c.addLine(to: CGPoint(x: Double(w), y: y)); c.strokePath() }
    let path = CGMutablePath()
    for ring in rings { path.move(to: pt(ring[0])); for r in ring.dropFirst() { path.addLine(to: pt(r)) }; path.closeSubpath() }
    card(c, path, LAND, border: 6)
    c.setStrokeColor(hex("#B9A76E", 0.6)); c.setLineWidth(3); c.addPath(path); c.strokePath()
    let msg = "Made with Natural Earth (naturalearthdata.com), public domain. Route is illustrative."
    let fs = Double(w) * 0.0145
    let tw = drawText(makeCtx(4, 4), msg, 0, 0, fs, hex(INK))
    fill(c, rect(24, Double(h) - 24 - fs * 2, tw + 28, fs * 1.9, r: 8), hex(CREAM, 0.92))
    _ = drawText(c, msg, 38, Double(h) - 24 - fs * 0.6, fs, hex(INK))
    finish(c, overlayImage(w, h), w, h)
    writePNG(c, out)
}

let a = CommandLine.arguments
guard a.count >= 4 else { print("usage: gen_media portrait|plate|clip OUT NAME|INDEX [TRACK.json]"); exit(2) }
switch a[1] {
case "portrait": portrait(a[2], Int(a[3])!)
case "plate": plate(a[2], a[3])
case "clip": clip(a[2], a[3], a.count > 4 ? a[4] : nil)
case "basemap": basemap(a[2], Int(a[3])!, Int(a[4])!, Double(a[5])!, Double(a[6])!, Double(a[7])!, Double(a[8])!, a[9])
default: print("unknown mode"); exit(2)
}
