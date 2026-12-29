// usage: segment IN.jpg OUT_MASK.png  -> writes a person mask (white = person) and prints the largest face box as JSON
// (x, y, w, h in pixels, origin top-left). Uses Apple's on-device Vision models; nothing leaves the Mac.
import Foundation
import Vision
import CoreImage
import ImageIO
import UniformTypeIdentifiers

let args = CommandLine.arguments
guard args.count == 3, let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: args[1]) as CFURL, nil),
      let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { print("usage: segment IN OUT"); exit(1) }
let W = CGFloat(img.width), H = CGFloat(img.height)

let seg = VNGeneratePersonSegmentationRequest()
seg.qualityLevel = .accurate
seg.outputPixelFormat = kCVPixelFormatType_OneComponent8
let faces = VNDetectFaceRectanglesRequest()
try VNImageRequestHandler(cgImage: img).perform([seg, faces])

guard let buf = seg.results?.first?.pixelBuffer else { print("no person"); exit(2) }
var mask = CIImage(cvPixelBuffer: buf)
mask = mask.transformed(by: CGAffineTransform(scaleX: W / mask.extent.width, y: H / mask.extent.height))
let ctx = CIContext()
guard let cg = ctx.createCGImage(mask, from: CGRect(x: 0, y: 0, width: W, height: H)),
      let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: args[2]) as CFURL, UTType.png.identifier as CFString, 1, nil) else { exit(3) }
CGImageDestinationAddImage(dst, cg, nil)
CGImageDestinationFinalize(dst)

let best = (faces.results ?? []).max { $0.boundingBox.width < $1.boundingBox.width }
if let f = best?.boundingBox {
    print(String(format: "{\"x\": %.1f, \"y\": %.1f, \"w\": %.1f, \"h\": %.1f}", f.minX * W, (1 - f.maxY) * H, f.width * W, f.height * H))
} else { print("{}") }
