// Native motion-graphics renderer for the film-editor skill. macOS frameworks only, nothing to install.
//
// Renders a JSON spec (the editable source of the graphic) to a PNG sequence with alpha and/or a
// ProRes 4444 movie with alpha, ready to import into Premiere as a replaceable asset.
//
//   swift motion_render.swift SPEC.json [--png DIR] [--mov FILE.mov [--replace]] [--size WxH] [--still FRAME]
//
// --mov refuses a path where anything already exists: give each revision a new file name (Premiere
// keeps showing a cached render of a file replaced in place). --replace overrides that for an earlier
// render of this graphic; the new movie is written beside it and swapped in only when complete.
// No output (--mov, --png, --still) may be inside a folder whose name contains "footage": originals
// are read-only.
//
// Spec: {"size":[1920,1080], "fps":30, "frames":90, "background":null, "layers":[ ... ]}
// Positions are fractions of the frame (0,0 = top left). Sizes and offsets are pixels at a 1080-pixel
// short side and scale with the output, so one spec renders at 16:9, 9:16 and 1:1 (--size).
// Layer types:  text  (text, font, size, tracking, color, position, align, stagger, mask)
//               line  (from, to, width, color)        rect (rect:[x,y,w,h], color)
//               image (image, rect:[x,y,w,h])
// "animate": {"opacity"|"fade"|"x"|"y"|"scale"|"reveal"|"draw"|"tracking": [{"f":0,"v":0},{"f":18,"v":1,"ease":"outCubic"}]}
// On staggered text, "opacity", "x" and "y" are delayed per glyph, so an exit written with them finishes late:
// stagger x glyph count frames after its last key. Use "fade" (whole layer, not staggered) for exits.
// Eases: linear inCubic outCubic inOutCubic outQuart outExpo outBack, or "bezier(x1,y1,x2,y2)".
// "stagger": frames of delay per glyph. "mask": true clips text to its resting box, so a y offset reveals it.
import Foundation
import CoreGraphics
import CoreText
import ImageIO
import AVFoundation
import Accelerate
import UniformTypeIdentifiers

struct Key: Decodable { let f: Double; let v: Double; let ease: String? }
struct Layer: Decodable {
    let type: String
    let text: String?; let font: String?; let size: Double?; let tracking: Double?
    let color: String?; let position: [Double]?; let align: String?
    let stagger: Double?; let mask: Bool?
    let from: [Double]?; let to: [Double]?; let width: Double?
    let rect: [Double]?; let image: String?
    let animate: [String: [Key]]?
}
struct Spec: Decodable { let size: [Int]; let fps: Double; let frames: Int; let background: String?; let layers: [Layer] }

func fail(_ m: String) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(1) }

// ---- easing ----
func bezier(_ x1: Double, _ y1: Double, _ x2: Double, _ y2: Double, _ x: Double) -> Double {
    func c(_ t: Double, _ a: Double, _ b: Double) -> Double { 3 * a * t * (1 - t) * (1 - t) + 3 * b * t * t * (1 - t) + t * t * t }
    var lo = 0.0, hi = 1.0, t = x
    for _ in 0..<24 { let v = c(t, x1, x2); if v < x { lo = t } else { hi = t }; t = (lo + hi) / 2 }
    return c(t, y1, y2)
}
func ease(_ name: String?, _ t: Double) -> Double {
    switch name ?? "linear" {
    case "linear": return t
    case "inCubic": return t * t * t
    case "outCubic": return 1 - pow(1 - t, 3)
    case "inOutCubic": return t < 0.5 ? 4 * t * t * t : 1 - pow(-2 * t + 2, 3) / 2
    case "outQuart": return 1 - pow(1 - t, 4)
    case "outExpo": return t >= 1 ? 1 : 1 - pow(2, -10 * t)
    case "outBack": let c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * pow(t - 1, 3) + c1 * pow(t - 1, 2)
    case let s where s.hasPrefix("bezier("):
        let n = s.dropFirst(7).dropLast().split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
        if n.count == 4 { return bezier(n[0], n[1], n[2], n[3], t) }
        fail("bad ease: \(s)")
    default: fail("unknown ease: \(name!)")
    }
}
func value(_ layer: Layer, _ prop: String, _ frame: Double, _ dflt: Double) -> Double {
    guard let keys = layer.animate?[prop], !keys.isEmpty else { return dflt }
    if frame <= keys[0].f { return keys[0].v }
    for i in 1..<keys.count where frame <= keys[i].f {
        let a = keys[i - 1], b = keys[i]
        let t = b.f > a.f ? (frame - a.f) / (b.f - a.f) : 1
        return a.v + (b.v - a.v) * ease(b.ease, t)
    }
    return keys[keys.count - 1].v
}

func color(_ hex: String?, alpha: Double = 1) -> CGColor {
    var s = (hex ?? "#FFFFFF"); if s.hasPrefix("#") { s.removeFirst() }
    guard s.count == 6 || s.count == 8, let v = UInt64(s, radix: 16) else { fail("bad colour: \(hex ?? "")") }
    let hasA = s.count == 8
    let r = Double((v >> (hasA ? 24 : 16)) & 255) / 255, g = Double((v >> (hasA ? 16 : 8)) & 255) / 255
    let b = Double((v >> (hasA ? 8 : 0)) & 255) / 255, a = hasA ? Double(v & 255) / 255 : 1
    return CGColor(colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!, components: [r, g, b, a * alpha])!
}

// ---- arguments ----
var args = Array(CommandLine.arguments.dropFirst())
guard let specPath = args.first, !specPath.hasPrefix("--") else { fail("usage: motion_render.swift SPEC.json [--png DIR] [--mov FILE [--replace]] [--size WxH] [--still FRAME]") }
func opt(_ name: String) -> String? { if let i = args.firstIndex(of: name), i + 1 < args.count { return args[i + 1] }; return nil }
let replace = args.contains("--replace")
// Original media is read-only: refuse any output inside a footage folder, judged on the absolute path
// with symlinks resolved (a link from elsewhere into the footage folder is refused too).
func resolved(_ url: URL) -> URL {
    // realpath of the nearest existing ancestor, with the not-yet-existing tail appended
    var u = url, tail: [String] = []
    while !FileManager.default.fileExists(atPath: u.path) && u.path != "/" { tail.insert(u.lastPathComponent, at: 0); u = u.deletingLastPathComponent() }
    guard let r = realpath(u.path, nil) else { return url }
    defer { free(r) }
    return tail.reduce(URL(fileURLWithPath: String(cString: r))) { $0.appendingPathComponent($1) }
}
func refuseFootage(_ path: String, _ what: String) {
    let url = URL(fileURLWithPath: path).standardizedFileURL
    for u in [url, resolved(url)] {
        if u.pathComponents.contains(where: { $0.lowercased().contains("footage") }) {
            fail("refused: \(what) \(u.path) is inside a footage folder; originals are read-only. Render into the project's graphics/ folder.")
        }
    }
}
for (flag, what) in [("--mov", "movie"), ("--png", "PNG folder")] { if let p = opt(flag) { refuseFootage(p, what) } }
if opt("--still") != nil { refuseFootage(opt("--png") ?? FileManager.default.currentDirectoryPath, "still") }
let spec: Spec
do { spec = try JSONDecoder().decode(Spec.self, from: Data(contentsOf: URL(fileURLWithPath: specPath))) } catch { fail("cannot read spec: \(error)") }
var W = spec.size[0], H = spec.size[1]
if let s = opt("--size") { let p = s.lowercased().split(separator: "x").compactMap { Int($0) }; if p.count == 2 { W = p[0]; H = p[1] } else { fail("bad --size") } }
let unit = Double(min(W, H)) / 1080.0          // pixel sizes in the spec are for a 1080 short side
let specDir = URL(fileURLWithPath: specPath).deletingLastPathComponent()
let sRGB = CGColorSpace(name: CGColorSpace.sRGB)!
let bitmapInfo = CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue  // BGRA
var images: [String: CGImage] = [:]

// ---- drawing ----
func drawText(_ l: Layer, _ ctx: CGContext, _ frame: Double) {
    let size = (l.size ?? 64) * unit
    let font = CTFontCreateWithName((l.font ?? "Helvetica Neue") as CFString, size, nil)
    let tracking = value(l, "tracking", frame, l.tracking ?? 0) * unit
    let attr = NSAttributedString(string: l.text ?? "", attributes: [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
        NSAttributedString.Key(kCTKernAttributeName as String): tracking])
    let line = CTLineCreateWithAttributedString(attr)
    var ascent: CGFloat = 0, descent: CGFloat = 0, leading: CGFloat = 0
    let width = Double(CTLineGetTypographicBounds(line, &ascent, &descent, &leading)) - tracking  // no kern after the last glyph
    let pos = l.position ?? [0.5, 0.5]
    let scale = value(l, "scale", frame, 1)
    var x0 = pos[0] * Double(W)
    switch l.align ?? "center" { case "left": break; case "right": x0 -= width; default: x0 -= width / 2 }
    let baseline = Double(H) * (1 - pos[1]) - (Double(ascent) - Double(descent)) / 2   // vertical centre on the cap/x band
    let box = CGRect(x: x0, y: baseline - Double(descent), width: width, height: Double(ascent + descent))

    ctx.saveGState()
    if scale != 1 { ctx.translateBy(x: box.midX, y: box.midY); ctx.scaleBy(x: scale, y: scale); ctx.translateBy(x: -box.midX, y: -box.midY) }
    if l.mask == true { ctx.clip(to: box.insetBy(dx: -2, dy: -1)) }
    let reveal = value(l, "reveal", frame, 1)
    if reveal < 1 { ctx.clip(to: CGRect(x: box.minX - 2, y: box.minY - size, width: (box.width + 4) * reveal, height: box.height + 2 * size)) }
    var index = 0.0
    for run in CTLineGetGlyphRuns(line) as! [CTRun] {
        let n = CTRunGetGlyphCount(run)
        var glyphs = [CGGlyph](repeating: 0, count: n), points = [CGPoint](repeating: .zero, count: n)
        CTRunGetGlyphs(run, CFRange(location: 0, length: n), &glyphs)
        CTRunGetPositions(run, CFRange(location: 0, length: n), &points)
        let runFont = (CTRunGetAttributes(run) as NSDictionary)[kCTFontAttributeName as String] as! CTFont
        for i in 0..<n {
            let local = frame - index * (l.stagger ?? 0)
            let alpha = value(l, "opacity", local, 1) * value(l, "fade", frame, 1)   // "fade" is never staggered
            if alpha > 0.001 {
                ctx.setFillColor(color(l.color, alpha: alpha))
                var p = CGPoint(x: x0 + Double(points[i].x) + value(l, "x", local, 0) * unit,
                                y: baseline + Double(points[i].y) - value(l, "y", local, 0) * unit)
                var g = glyphs[i]
                CTFontDrawGlyphs(runFont, &g, &p, 1, ctx)
            }
            index += 1
        }
    }
    ctx.restoreGState()
}

func drawLine(_ l: Layer, _ ctx: CGContext, _ frame: Double) {
    guard let a = l.from, let b = l.to else { fail("line needs from and to") }
    let d = value(l, "draw", frame, 1), alpha = value(l, "opacity", frame, 1)
    if d <= 0 || alpha <= 0 { return }
    let ax = a[0] * Double(W), ay = Double(H) * (1 - a[1]), bx = b[0] * Double(W), by = Double(H) * (1 - b[1])
    ctx.setStrokeColor(color(l.color, alpha: alpha)); ctx.setLineWidth((l.width ?? 2) * unit); ctx.setLineCap(.butt)
    ctx.move(to: CGPoint(x: ax + value(l, "x", frame, 0) * unit, y: ay - value(l, "y", frame, 0) * unit))
    ctx.addLine(to: CGPoint(x: ax + (bx - ax) * d + value(l, "x", frame, 0) * unit, y: ay + (by - ay) * d - value(l, "y", frame, 0) * unit))
    ctx.strokePath()
}

func layerRect(_ l: Layer, _ frame: Double) -> CGRect {
    guard let r = l.rect, r.count == 4 else { fail("\(l.type) needs rect:[x,y,w,h]") }
    let s = value(l, "scale", frame, 1)
    let w = r[2] * Double(W) * s, h = r[3] * Double(H) * s
    let cx = (r[0] + r[2] / 2) * Double(W) + value(l, "x", frame, 0) * unit
    let cy = Double(H) * (1 - (r[1] + r[3] / 2)) - value(l, "y", frame, 0) * unit
    return CGRect(x: cx - w / 2, y: cy - h / 2, width: w, height: h)
}

func drawRect(_ l: Layer, _ ctx: CGContext, _ frame: Double) {
    let alpha = value(l, "opacity", frame, 1), reveal = value(l, "reveal", frame, 1)
    if alpha <= 0 || reveal <= 0 { return }
    var r = layerRect(l, frame); r.size.width *= reveal
    ctx.setFillColor(color(l.color, alpha: alpha)); ctx.fill(r)
}

func drawImage(_ l: Layer, _ ctx: CGContext, _ frame: Double) {
    guard let name = l.image else { fail("image layer needs image") }
    if images[name] == nil {
        let url = name.hasPrefix("/") ? URL(fileURLWithPath: name) : specDir.appendingPathComponent(name)
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil), let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { fail("cannot read image: \(url.path)") }
        images[name] = img
    }
    let img = images[name]!, frameRect = layerRect(Layer(type: "rect", text: nil, font: nil, size: nil, tracking: nil, color: nil, position: nil, align: nil,
                                                          stagger: nil, mask: nil, from: nil, to: nil, width: nil, rect: l.rect, image: nil, animate: nil), frame)
    // The rect is a fixed window; the picture fills it and moves or scales inside it (a slow push or drift).
    let s = max(frameRect.width / CGFloat(img.width), frameRect.height / CGFloat(img.height)) * value(l, "scale", frame, 1)
    let w = CGFloat(img.width) * s, h = CGFloat(img.height) * s
    ctx.saveGState(); ctx.clip(to: frameRect); ctx.setAlpha(value(l, "opacity", frame, 1)); ctx.interpolationQuality = .high
    ctx.draw(img, in: CGRect(x: frameRect.midX - w / 2 + value(l, "x", frame, 0) * unit, y: frameRect.midY - h / 2 - value(l, "y", frame, 0) * unit, width: w, height: h))
    ctx.restoreGState()
}

func render(_ frame: Int) -> CGContext {
    guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4, space: sRGB, bitmapInfo: bitmapInfo) else { fail("cannot create context") }
    ctx.setShouldAntialias(true); ctx.setAllowsFontSmoothing(false)   // grayscale antialiasing only: no colour fringes on alpha
    if let bg = spec.background { ctx.setFillColor(color(bg)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H)) }
    for l in spec.layers {
        switch l.type {
        case "text": drawText(l, ctx, Double(frame))
        case "line": drawLine(l, ctx, Double(frame))
        case "rect": drawRect(l, ctx, Double(frame))
        case "image": drawImage(l, ctx, Double(frame))
        default: fail("unknown layer type: \(l.type)")
        }
    }
    return ctx
}

func writePNG(_ ctx: CGContext, _ url: URL) {
    guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else { fail("cannot write \(url.path)") }
    CGImageDestinationAddImage(dst, img, nil)
    if !CGImageDestinationFinalize(dst) { fail("cannot write \(url.path)") }
}

// ---- outputs ----
for l in spec.layers where l.type == "text" {
    let f = CTFontCreateWithName((l.font ?? "Helvetica Neue") as CFString, 12, nil)
    let got = CTFontCopyPostScriptName(f) as String, family = CTFontCopyFamilyName(f) as String
    if let want = l.font, got != want, family != want, (CTFontCopyFullName(f) as String) != want {
        FileHandle.standardError.write("warning: font \"\(want)\" not found, using \"\(got)\"\n".data(using: .utf8)!)
    }
}

if let s = opt("--still"), let n = Int(s) {
    let out = URL(fileURLWithPath: opt("--png") ?? ".").appendingPathComponent(String(format: "still_%04d.png", n))
    try? FileManager.default.createDirectory(at: out.deletingLastPathComponent(), withIntermediateDirectories: true)
    writePNG(render(n), out); print(out.path); exit(0)
}

var pngDir: URL? = nil
if let d = opt("--png") {
    pngDir = URL(fileURLWithPath: d); try? FileManager.default.createDirectory(at: pngDir!, withIntermediateDirectories: true)
    // Frames from an earlier, longer render would otherwise stay behind and be imported with the new ones.
    for f in (try? FileManager.default.contentsOfDirectory(atPath: d)) ?? [] where f.hasPrefix("frame_") && f.hasSuffix(".png") {
        try? FileManager.default.removeItem(at: pngDir!.appendingPathComponent(f))
    }
}
var writer: AVAssetWriter? = nil, input: AVAssetWriterInput? = nil, adaptor: AVAssetWriterInputPixelBufferAdaptor? = nil
var movFinal: URL? = nil, movTemp: URL? = nil   // the movie is written to movTemp and moved to movFinal when complete
if let m = opt("--mov") {
    guard m.lowercased().hasSuffix(".mov") else { fail("--mov needs a .mov path") }
    let url = URL(fileURLWithPath: m).standardizedFileURL
    // attributesOfItem does not follow a final symlink, so a link or a dangling link also counts as existing.
    if let attrs = try? FileManager.default.attributesOfItem(atPath: url.path) {
        if !replace { fail("refused: \(url.path) already exists. Use a new file name for each revision (e.g. _v03.mov), or pass --replace to overwrite an earlier render of this graphic.") }
        if (attrs[.type] as? FileAttributeType) != .typeRegular { fail("refused: \(url.path) exists and is not a regular file; --replace only replaces an earlier render") }
    }
    movFinal = url
    movTemp = url.deletingLastPathComponent().appendingPathComponent(".\(url.deletingPathExtension().lastPathComponent).rendering-\(getpid()).mov")
    try? FileManager.default.removeItem(at: movTemp!)                     // our own leftover name only
    do { writer = try AVAssetWriter(outputURL: movTemp!, fileType: .mov) } catch { fail("cannot create movie: \(error)") }
    input = AVAssetWriterInput(mediaType: .video, outputSettings: [
        AVVideoCodecKey: AVVideoCodecType.proRes4444, AVVideoWidthKey: W, AVVideoHeightKey: H,
        AVVideoColorPropertiesKey: [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
                                    AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
                                    AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]])
    adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input!, sourcePixelBufferAttributes: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
    writer!.add(input!)
    guard writer!.startWriting() else { fail("cannot start movie: \(String(describing: writer!.error))") }
    writer!.startSession(atSourceTime: .zero)
}
if pngDir == nil && writer == nil { fail("nothing to do: pass --png DIR and/or --mov FILE (or --still N)") }

let timescale = Int32((spec.fps * 1000).rounded())
for n in 0..<spec.frames {
    let ctx = render(n)
    if let d = pngDir { writePNG(ctx, d.appendingPathComponent(String(format: "frame_%04d.png", n))) }
    if let a = adaptor, let i = input {
        var pb: CVPixelBuffer? = nil
        CVPixelBufferPoolCreatePixelBuffer(nil, a.pixelBufferPool!, &pb)
        guard let buf = pb else { fail("no pixel buffer") }
        CVPixelBufferLockBaseAddress(buf, [])
        var src = vImage_Buffer(data: ctx.data, height: vImagePixelCount(H), width: vImagePixelCount(W), rowBytes: ctx.bytesPerRow)
        var dst = vImage_Buffer(data: CVPixelBufferGetBaseAddress(buf), height: vImagePixelCount(H), width: vImagePixelCount(W), rowBytes: CVPixelBufferGetBytesPerRow(buf))
        vImageUnpremultiplyData_RGBA8888(&src, &dst, vImage_Flags(kvImageNoFlags))   // alpha is the last byte in BGRA too; the movie carries straight alpha
        CVPixelBufferUnlockBaseAddress(buf, [])
        CVBufferSetAttachment(buf, kCVImageBufferAlphaChannelModeKey, kCVImageBufferAlphaChannelMode_StraightAlpha, .shouldPropagate)
        while !i.isReadyForMoreMediaData {
            if writer!.status == .failed || writer!.status == .cancelled { fail("movie failed: \(String(describing: writer!.error))") }
            usleep(2000)
        }
        if !a.append(buf, withPresentationTime: CMTime(value: CMTimeValue(n) * 1000, timescale: timescale)) { fail("append failed: \(String(describing: writer!.error))") }
    }
}
if let w = writer, let i = input {
    i.markAsFinished()
    w.endSession(atSourceTime: CMTime(value: CMTimeValue(spec.frames) * 1000, timescale: timescale))
    let done = DispatchSemaphore(value: 0)
    w.finishWriting { done.signal() }
    done.wait()
    if w.status != .completed { try? FileManager.default.removeItem(at: movTemp!); fail("movie failed: \(String(describing: w.error))") }
    do {
        if FileManager.default.fileExists(atPath: movFinal!.path) {
            _ = try FileManager.default.replaceItemAt(movFinal!, withItemAt: movTemp!)   // only reached with --replace
        } else {
            try FileManager.default.moveItem(at: movTemp!, to: movFinal!)            // fails if a file appeared meanwhile
        }
    } catch { try? FileManager.default.removeItem(at: movTemp!); fail("cannot move the finished movie into place: \(error)") }
}
print("rendered \(spec.frames) frames at \(W)x\(H), \(spec.fps) fps" + (pngDir != nil ? " -> \(pngDir!.path)" : "") + (opt("--mov") != nil ? " -> \(opt("--mov")!)" : ""))
