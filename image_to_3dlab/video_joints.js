// Find people's joints in pictures with macOS' own Vision framework. Run by image_to_3dlab/video_hands.py:
//
//     osascript -l JavaScript video_joints.js picture1.png picture2.png ...
//
// Prints one line of JSON, one answer for each picture: [{file, bodies: [{joint: [x, y, sure], ...}, ...]}
// | {file, error}, ...]. x and y are shares of the picture from its top left corner, sure is 0 to 1, and a
// joint that was not seen has sure 0. The names are Vision's own; its "hand" is the wrist and its "forearm"
// the elbow. It knows people only: an animal gets no body. Nothing is downloaded and nothing leaves the Mac.
ObjC.import('Vision');
ObjC.import('Foundation');

function run(argv) {
  const found = [];
  for (const picture of argv) {
    const failed = Ref();
    const handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(picture), $.NSDictionary.dictionary);
    const request = $.VNDetectHumanBodyPoseRequest.alloc.init;
    if (!handler.performRequestsError($.NSArray.arrayWithObject(request), failed)) {
      found.push({ file: picture, error: ObjC.unwrap(failed[0].localizedDescription) });
      continue;
    }
    const bodies = [];
    for (let number = 0; number < Number(request.results.count); number++) {
      const seen = request.results.objectAtIndex(number);
      const body = {};
      for (const name of ObjC.deepUnwrap(seen.availableJointNames)) {
        const joint = seen.recognizedPointForJointNameError(name, failed);
        body[name] = [Number(joint.x), 1 - Number(joint.y), Number(joint.confidence)];
      }
      bodies.push(body);
    }
    found.push({ file: picture, bodies });
  }
  return JSON.stringify(found);
}
