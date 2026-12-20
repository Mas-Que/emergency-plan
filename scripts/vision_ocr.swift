// Local, single-page OCR. Do not persist images or send document text to a service.
import Foundation
import ImageIO
import Vision

func recognize(_ image: CGImage, _ orientation: CGImagePropertyOrientation) throws -> [String] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, orientation: orientation).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
}

func score(_ lines: [String]) -> Int {
    lines.joined().unicodeScalars.filter { (0x4E00...0x9FFF).contains($0.value) }.count
}

let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(1) }
do {
    var lines = try recognize(image, .up)
    // A portrait scan may have been embedded sideways without PDF rotation metadata.
    if image.width > image.height || score(lines) < 4 {
        for direction in [CGImagePropertyOrientation.left, .right] {
            let candidate = try recognize(image, direction)
            if score(candidate) > score(lines) { lines = candidate }
        }
    }
    print(lines.joined(separator: "\n"))
} catch {
    exit(1)
}
