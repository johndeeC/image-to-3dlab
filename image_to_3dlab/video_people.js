// Find the people in pictures with macOS' own Vision framework. Run by image_to_3dlab/video_people.py:
//
//     osascript -l JavaScript video_people.js OUT_FOLDER picture1.png picture2.png ...
//
// For each picture it writes one grey PNG per person found (white where that person is) into
// OUT_FOLDER, and prints one line of JSON: [{file, masks: [path, ...]} | {file, error}, ...].
// Vision finds at most four people in a picture, and its numbering is its own: it does not keep
// the same person under the same number from one picture to the next. Nothing is downloaded and
// nothing leaves the Mac. Needs macOS 14 or newer.
ObjC.import('Vision');
ObjC.import('CoreImage');
ObjC.import('Foundation');
ObjC.import('CoreGraphics');

function run(argv) {
  const out = argv[0];
  const found = [];
  const context = $.CIContext.context;
  const grey = $.CGColorSpaceCreateWithName($.kCGColorSpaceLinearGray);
  for (const picture of argv.slice(1)) {
    const failed = Ref();
    const handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(picture), $.NSDictionary.dictionary);
    const request = $.VNGeneratePersonInstanceMaskRequest.alloc.init;
    if (!handler.performRequestsError($.NSArray.arrayWithObject(request), failed)) {
      found.push({ file: picture, error: ObjC.unwrap(failed[0].localizedDescription) });
      continue;
    }
    const seen = request.results.count > 0 ? request.results.firstObject : null;
    const people = seen ? Number(seen.allInstances.count) : 0;
    const stem = ObjC.unwrap($(picture).lastPathComponent.stringByDeletingPathExtension);
    const one = { file: picture, masks: [] };
    for (let person = 1; person <= people; person++) {
      const buffer = seen.generateScaledMaskForImageForInstancesFromRequestHandlerError($.NSIndexSet.indexSetWithIndex(person), handler, failed);
      const name = `${out}/${stem}_${person}.png`;
      const wrote = context.writePNGRepresentationOfImageToURLFormatColorSpaceOptionsError(
        $.CIImage.imageWithCVPixelBuffer(buffer), $.NSURL.fileURLWithPath(name), $.kCIFormatL8, grey, $.NSDictionary.dictionary, failed);
      if (wrote) one.masks.push(name);
    }
    found.push(one);
  }
  return JSON.stringify(found);
}
