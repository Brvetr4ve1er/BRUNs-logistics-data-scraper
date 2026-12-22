// Taking a photo and turning it into a clean JPEG. Nothing here is written anywhere.
const LONG_SIDE = 3000;
const JPEG_QUALITY = 0.9;

/** Shows the rear camera in `video`. Throws the browser's error when there is none or it is refused. */
export async function openCamera(video) {
  if (!navigator.mediaDevices?.getUserMedia) throw new DOMException("No camera in this browser.", "NotFoundError");
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 4032 }, height: { ideal: 3024 } } });
  const close = () => stream.getTracks().forEach(track => track.stop());
  video.muted = true; // iPhones only start silent videos by themselves
  video.srcObject = stream;
  try {
    await video.play();
  } catch (error) {
    close(); // the user already left this screen
    throw error;
  }
  return { take: () => takePhoto(video, stream.getVideoTracks()[0]), close };
}

async function takePhoto(video, track) {
  if ("ImageCapture" in window) {
    try {
      const picture = await inTime(new ImageCapture(track).takePhoto(), 8000).then(createImageBitmap);
      // A few phones hand back a thumbnail. The live picture is then the better one.
      if (Math.max(picture.width, picture.height) >= Math.max(video.videoWidth, video.videoHeight)) {
        return toCanvas(picture, picture.width, picture.height);
      }
    } catch (error) {
      console.warn("takePhoto failed, using the live picture.", error);
    }
  }
  return toCanvas(video, video.videoWidth, video.videoHeight);
}

function inTime(promise, milliseconds) {
  return Promise.race([promise, new Promise((_, reject) => setTimeout(() => reject(new Error("Too slow")), milliseconds))]);
}

export async function fromFile(file) {
  const picture = await createImageBitmap(file);
  return toCanvas(picture, picture.width, picture.height);
}

/** Drawing the pixels anew leaves out everything else in the file: place, time, phone model. */
function toCanvas(source, width, height) {
  const scale = Math.min(1, LONG_SIDE / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext("2d");
  context.imageSmoothingQuality = "high";
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  source.close?.();
  return canvas;
}

export async function toJpeg(canvas) {
  const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
  if (!blob) throw new Error("The photo could not be prepared.");
  return new Uint8Array(await blob.arrayBuffer());
}
