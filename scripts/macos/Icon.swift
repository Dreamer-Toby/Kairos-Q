import Cocoa

let directory = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
for size in [16, 32, 64, 128, 256, 512, 1024] {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let graphics = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = graphics
    let context = graphics.cgContext
    context.scaleBy(x: CGFloat(size)/1024, y: CGFloat(size)/1024)
    let card = NSBezierPath(roundedRect: NSRect(x: 65, y: 65, width: 894, height: 894), xRadius: 194, yRadius: 194)
    NSGradient(starting: NSColor(calibratedRed: 0.07, green: 0.30, blue: 0.30, alpha: 1),
               ending: NSColor(calibratedRed: 0.11, green: 0.46, blue: 0.41, alpha: 1))!.draw(in: card, angle: 65)
    // K monogram and rising candles, kept bold at Finder/Dock sizes.
    NSColor(calibratedRed: 0.94, green: 0.96, blue: 0.88, alpha: 1).setStroke()
    let k = NSBezierPath(); k.lineWidth = 78; k.lineCapStyle = .round; k.lineJoinStyle = .round
    k.move(to: NSPoint(x: 294, y: 290)); k.line(to: NSPoint(x: 294, y: 735))
    k.move(to: NSPoint(x: 555, y: 735)); k.line(to: NSPoint(x: 310, y: 505)); k.line(to: NSPoint(x: 555, y: 290)); k.stroke()
    NSColor(calibratedRed: 0.88, green: 0.71, blue: 0.38, alpha: 1).set()
    for (x, y, height) in [(680.0, 365.0, 170.0), (798.0, 520.0, 190.0)] {
        let wick = NSBezierPath(); wick.lineWidth = 14
        wick.move(to: NSPoint(x: x, y: y-45)); wick.line(to: NSPoint(x: x, y: y+height+45)); wick.stroke()
        NSBezierPath(roundedRect: NSRect(x: x-30, y: y, width: 60, height: height), xRadius: 9, yRadius: 9).fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    let png = bitmap.representation(using: .png, properties: [:])!
    if [16, 32, 128, 256, 512].contains(size) { try png.write(to: directory.appendingPathComponent("icon_\(size)x\(size).png")) }
    if [32, 64, 256, 512, 1024].contains(size) { try png.write(to: directory.appendingPathComponent("icon_\(size/2)x\(size/2)@2x.png")) }
}
