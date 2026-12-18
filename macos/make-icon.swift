// Draws the Mindspace icon (Mindspace.app and Mindspace Browser): a glowing grain-cloud orb with a neuron web inside and an orbit
// ring, on the usual macOS rounded square. Run:  swift make-icon.swift icon.png  (1024 × 1024)
import AppKit

let size = 1024
let S = CGFloat(size), C = CGPoint(x: S / 2, y: S / 2)
let cs = CGColorSpace(name: CGColorSpace.sRGB)!
let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor { CGColor(srgbRed: r, green: g, blue: b, alpha: a) }
func gradient(_ stops: [(CGColor, CGFloat)]) -> CGGradient {
    CGGradient(colorsSpace: cs, colors: stops.map { $0.0 } as CFArray, locations: stops.map { $0.1 })!
}
var seed: UInt64 = 20261218
func rnd() -> CGFloat { seed = seed &* 6364136223846793005 &+ 1442695040888963407; return CGFloat(seed >> 11) / CGFloat(1 << 53) }

// the rounded square
let tile = CGRect(x: 100, y: 100, width: S - 200, height: S - 200)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 30, color: rgb(0, 0, 0, 0.45))
ctx.addPath(CGPath(roundedRect: tile, cornerWidth: 186, cornerHeight: 186, transform: nil))
ctx.setFillColor(rgb(0.03, 0.03, 0.07)); ctx.fillPath()
ctx.restoreGState()
ctx.saveGState()
ctx.addPath(CGPath(roundedRect: tile, cornerWidth: 186, cornerHeight: 186, transform: nil)); ctx.clip()
ctx.drawRadialGradient(gradient([(rgb(0.12, 0.09, 0.30), 0), (rgb(0.05, 0.04, 0.13), 0.55), (rgb(0.02, 0.02, 0.05), 1)]),
                       startCenter: CGPoint(x: C.x, y: C.y + 20), startRadius: 0, endCenter: CGPoint(x: C.x, y: C.y + 20),
                       endRadius: 560, options: [.drawsAfterEndLocation])
// faint grid
ctx.setStrokeColor(rgb(0.43, 0.9, 1, 0.05)); ctx.setLineWidth(1.5)
for i in stride(from: 100, through: 924, by: 48) {
    ctx.move(to: CGPoint(x: CGFloat(i), y: 100)); ctx.addLine(to: CGPoint(x: CGFloat(i), y: 924))
    ctx.move(to: CGPoint(x: 100, y: CGFloat(i))); ctx.addLine(to: CGPoint(x: 924, y: CGFloat(i)))
}
ctx.strokePath()

// glow behind the orb
ctx.drawRadialGradient(gradient([(rgb(0.48, 0.34, 1, 0.55), 0), (rgb(0.30, 0.18, 0.85, 0.18), 0.55), (rgb(0.2, 0.1, 0.6, 0), 1)]),
                       startCenter: C, startRadius: 0, endCenter: C, endRadius: 360, options: [])

// orbit ring, tilted, in the HUD's cyan: the far half goes behind the orb, the near half in front
func ring(_ near: Bool) {
    ctx.saveGState()
    ctx.translateBy(x: C.x, y: C.y); ctx.rotate(by: -0.32)
    var t = CGAffineTransform(scaleX: 1, y: 0.26)
    let arc = CGMutablePath()
    arc.addArc(center: .zero, radius: 330, startAngle: near ? .pi : 0, endAngle: near ? 2 * .pi : .pi, clockwise: false, transform: t)
    t = .identity
    ctx.addPath(arc)
    ctx.setShadow(offset: .zero, blur: near ? 18 : 10, color: rgb(0.43, 0.9, 1, near ? 0.9 : 0.4))
    ctx.setStrokeColor(rgb(0.43, 0.9, 1, near ? 0.9 : 0.35)); ctx.setLineWidth(near ? 6 : 4.5); ctx.setLineCap(.round)
    ctx.strokePath()
    ctx.restoreGState()
}
ring(false)

// the orb: grains, brighter toward the middle, added up as light
let R: CGFloat = 250
ctx.setBlendMode(.plusLighter)
for _ in 0..<34000 {
    let th = rnd() * 2 * .pi, ph = acos(2 * rnd() - 1)
    let core = rnd() < 0.14
    let r = core ? R * 0.55 * pow(rnd(), 1.3) : R * (0.32 + 0.68 * pow(rnd(), 0.5)) * (1 + 0.05 * sin(th * 3 + ph * 2))
    let x = r * sin(ph) * cos(th), y = r * cos(ph), z = r * sin(ph) * sin(th)
    let front = 0.5 + 0.5 * z / max(r, 1), inner = 1 - r / R
    let t = min(1, 0.1 + inner * 0.9 + (core ? 0.5 : 0))
    let col = rgb(0.42 + 0.58 * t, 0.30 + 0.66 * t, 1.0, (core ? 0.16 : 0.09) * (0.45 + 0.75 * front))
    let s = (core ? 3.2 : 2.6) * (0.6 + rnd())
    ctx.setFillColor(col)
    ctx.fillEllipse(in: CGRect(x: C.x + x - s / 2, y: C.y + y - s / 2, width: s, height: s))
}
// neuron web
var pts: [CGPoint] = []
while pts.count < 70 {
    let x = (rnd() * 2 - 1) * R * 0.8, y = (rnd() * 2 - 1) * R * 0.8
    if hypot(x, y) < R * 0.8 { pts.append(CGPoint(x: C.x + x, y: C.y + y)) }
}
ctx.setLineWidth(1.4)
for (i, p) in pts.enumerated() {
    let near = pts.enumerated().filter { $0.offset != i }.sorted { hypot($0.element.x - p.x, $0.element.y - p.y) < hypot($1.element.x - p.x, $1.element.y - p.y) }.prefix(2)
    for q in near where hypot(q.element.x - p.x, q.element.y - p.y) < 105 {
        ctx.setStrokeColor(rgb(0.85, 0.8, 1, 0.13)); ctx.move(to: p); ctx.addLine(to: q.element); ctx.strokePath()
    }
    ctx.setFillColor(rgb(0.95, 0.92, 1, 0.38)); ctx.fillEllipse(in: CGRect(x: p.x - 2.6, y: p.y - 2.6, width: 5.2, height: 5.2))
}
// white-hot core
ctx.drawRadialGradient(gradient([(rgb(1, 1, 1, 0.95), 0), (rgb(0.86, 0.8, 1, 0.55), 0.25), (rgb(0.55, 0.4, 1, 0), 1)]),
                       startCenter: C, startRadius: 0, endCenter: C, endRadius: 120, options: [])
ctx.setBlendMode(.normal)

ring(true)
ctx.restoreGState()

let rep = NSBitmapImageRep(cgImage: ctx.makeImage()!)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
