// contact_sheet.swift: labelled contact sheets with CoreGraphics (film-editor skill). macOS only.
// Usage: contact_sheet SPEC.json OUT.jpg
//   (compiled and cached by triage_sheets.py / deep_sheets.py; or run directly: swift scripts/contact_sheet.swift SPEC.json OUT.jpg)
// SPEC: {"columns":6,"cell":320,"title":"...","items":[{"image":"/path.jpg","label":"V0012","sub":"0:14 · speech"}]}
// Images are scaled to fit the cell (aspect kept, letterboxed); a label strip goes under each cell.
// Output is a downscaled JPEG (quality 0.72). Local only: reads images, writes one file.
import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
import CoreText

struct Item: Decodable { let image: String; let label: String; let sub: String? }
struct Spec: Decodable { let columns: Int; let cell: Int; let title: String?; let items: [Item] }

let args = CommandLine.arguments
let usage = "usage: contact_sheet SPEC.json OUT.jpg\n"
if args.count == 2 && (args[1] == "--help" || args[1] == "-h") {
    print(usage, terminator: ""); exit(0)
}
guard args.count == 3, let data = FileManager.default.contents(atPath: args[1]),
      let spec = try? JSONDecoder().decode(Spec.self, from: data) else {
    FileHandle.standardError.write(usage.data(using: .utf8)!); exit(2)
}
let cols = max(1, spec.columns), cell = CGFloat(spec.cell), strip: CGFloat = 34, pad: CGFloat = 6
let rows = max(1, Int(ceil(Double(spec.items.count) / Double(cols))))
let header: CGFloat = spec.title == nil ? 0 : 40
let W = CGFloat(cols) * (cell + pad) + pad
let H = header + CGFloat(rows) * (cell + strip + pad) + pad
let cs = CGColorSpace(name: CGColorSpace.sRGB)!
guard let ctx = CGContext(data: nil, width: Int(W), height: Int(H), bitsPerComponent: 8, bytesPerRow: 0,
                          space: cs, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { exit(1) }
ctx.setFillColor(CGColor(gray: 0.08, alpha: 1)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))

func text(_ s: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat, _ gray: CGFloat, bold: Bool = false) {
    let font = CTFontCreateWithName((bold ? "Helvetica-Bold" : "Helvetica") as CFString, size, nil)
    let attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(kCTFontAttributeName as String): font,
        NSAttributedString.Key(kCTForegroundColorAttributeName as String): CGColor(gray: gray, alpha: 1)]
    let line = CTLineCreateWithAttributedString(NSAttributedString(string: s, attributes: attrs))
    ctx.textPosition = CGPoint(x: x, y: y); CTLineDraw(line, ctx)
}
if let t = spec.title { text(t, pad + 4, H - 28, 20, 0.95, bold: true) }

for (i, it) in spec.items.enumerated() {
    let r = i / cols, c = i % cols
    let x0 = pad + CGFloat(c) * (cell + pad)
    let yTop = H - header - pad - CGFloat(r) * (cell + strip + pad)
    let box = CGRect(x: x0, y: yTop - cell, width: cell, height: cell)
    ctx.setFillColor(CGColor(gray: 0.0, alpha: 1)); ctx.fill(box)
    let opts = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: Int(cell * 1.5),
                kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary
    if let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: it.image) as CFURL, nil),
       let img = CGImageSourceCreateThumbnailAtIndex(src, 0, opts) {
        let iw = CGFloat(img.width), ih = CGFloat(img.height), s = min(cell / iw, cell / ih)
        let dw = iw * s, dh = ih * s
        ctx.draw(img, in: CGRect(x: box.midX - dw / 2, y: box.midY - dh / 2, width: dw, height: dh))
    } else { text("missing", x0 + 8, box.midY, 14, 0.6) }
    text(it.label, x0 + 4, yTop - cell - 15, 14, 1.0, bold: true)
    if let sub = it.sub { text(String(sub.prefix(Int(cell / 6.2))), x0 + 4, yTop - cell - 30, 11, 0.75) }
}
guard let out = ctx.makeImage(),
      let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: args[2]) as CFURL, UTType.jpeg.identifier as CFString, 1, nil)
else { exit(1) }
CGImageDestinationAddImage(dest, out, [kCGImageDestinationLossyCompressionQuality: 0.72] as CFDictionary)
exit(CGImageDestinationFinalize(dest) ? 0 : 1)
