// Person mattes with Apple's Vision framework (on this Mac, no download). Better on hair than small ONNX models.
// usage: vision-matte <list.txt: one image path per line> <outdir>   -> <outdir>/<same name>.png (8-bit grey)
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
let paths = try! String(contentsOfFile: args[1], encoding: .utf8).split(separator: "\n").map(String.init)
let outDir = args[2]
let context = CIContext()
let gray = CGColorSpace(name: CGColorSpace.linearGray)!
let request = VNGeneratePersonSegmentationRequest()
request.qualityLevel = .accurate
request.outputPixelFormat = kCVPixelFormatType_OneComponent8

// How much of the picture a grey mask covers (0...1).
func coverage(_ mask: CIImage) -> Float {
  var pixel = [Float](repeating: 0, count: 4)
  let mean = mask.applyingFilter("CIAreaAverage", parameters: [kCIInputExtentKey: CIVector(cgRect: mask.extent)])
  context.render(mean, toBitmap: &pixel, rowBytes: 16, bounds: CGRect(x: 0, y: 0, width: 1, height: 1),
                 format: .RGBAf, colorSpace: nil)
  return pixel[0]
}

// The person mask sometimes keeps part of the chair behind them. Apple's second cutout (the subject in front) is good
// at exactly that, so keep only what both agree on. If they disagree too much, the person mask wins.
func agreed(_ person: CIImage, _ handler: VNImageRequestHandler) -> CIImage {
  guard #available(macOS 14.0, *) else { return person }
  let front = VNGenerateForegroundInstanceMaskRequest()
  guard (try? handler.perform([front])) != nil, let found = front.results?.first,
        let buffer = try? found.generateScaledMaskForImage(forInstances: found.allInstances, from: handler)
  else { return person }
  var subject = CIImage(cvPixelBuffer: buffer)
  subject = subject.transformed(by: CGAffineTransform(scaleX: person.extent.width / subject.extent.width,
                                                      y: person.extent.height / subject.extent.height))
  subject = subject.clampedToExtent()
    .applyingFilter("CIMorphologyMaximum", parameters: [kCIInputRadiusKey: 5.0]).cropped(to: person.extent)
  let both = person.applyingFilter("CIMinimumCompositing", parameters: [kCIInputBackgroundImageKey: subject])
    .cropped(to: person.extent)
  return coverage(both) > 0.88 * coverage(person) ? both : person
}

for path in paths {
  autoreleasepool {
    let image = CIImage(contentsOf: URL(fileURLWithPath: path))!
    let handler = VNImageRequestHandler(ciImage: image)
    try! handler.perform([request])
    var mask = CIImage(cvPixelBuffer: request.results!.first!.pixelBuffer)
    mask = mask.transformed(by: CGAffineTransform(scaleX: image.extent.width / mask.extent.width,
                                                  y: image.extent.height / mask.extent.height))
    mask = agreed(mask, handler)
    let name = URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent
    try! context.writePNGRepresentation(of: mask, to: URL(fileURLWithPath: "\(outDir)/\(name).png"),
                                        format: .L8, colorSpace: gray)
  }
}
