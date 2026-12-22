// Quick checks on a photo while it can still be taken again. They only warn:
// the person holding the document decides. The limits were set on drawn documents
// blurred, darkened and lit in steps; adjust them once there are photos from real phones.
const SIDE = 1200; // the long side of the copy that is examined
const TILE = 40;

/** Returns any of "blur", "dark", "glare". */
export function problems(photo) {
  const scale = Math.min(1, SIDE / Math.max(photo.width, photo.height));
  const copy = document.createElement("canvas");
  copy.width = Math.round(photo.width * scale);
  copy.height = Math.round(photo.height * scale);
  const context = copy.getContext("2d", { willReadFrequently: true });
  context.imageSmoothingQuality = "high";
  context.drawImage(photo, 0, 0, copy.width, copy.height);
  const { sharpness, light, glare } = measure(context.getImageData(0, 0, copy.width, copy.height));
  return [light < 90 && "dark", light >= 90 && sharpness < 80 && "blur", glare && "glare"].filter(Boolean);
}

export function measure({ data, width, height }) {
  const grey = new Uint8Array(width * height);
  for (let i = 0; i < grey.length; i++) {
    grey[i] = 0.299 * data[4 * i] + 0.587 * data[4 * i + 1] + 0.114 * data[4 * i + 2];
  }
  const tiles = [];
  for (let top = 1; top + TILE < height; top += TILE) {
    for (let left = 1; left + TILE < width; left += TILE) tiles.push(tile(grey, width, top, left));
  }
  const from = (key, share) => tiles.map(t => t[key]).sort((a, b) => a - b)[Math.floor(tiles.length * share)] ?? 0;
  // Most of a picture is plain table or paper, so light and sharpness are judged on its best tiles.
  const light = from("mean", 0.85);
  // Camera noise looks sharp too. The plainest tiles show how much of it there is.
  const sharpness = (from("variance", 0.9) - from("variance", 0.1)) / (light / 255) ** 2;
  // White paper is evenly bright. Glare is a burnt-out patch on a page that is not.
  const burnt = tiles.filter(t => t.burnt > 0.9).length / tiles.length;
  return { sharpness, light, glare: burnt > 0.005 && light < 235 };
}

/** Mean, share of burnt-out pixels, and variance of the Laplacian (low when blurred). */
function tile(grey, width, top, left) {
  let sum = 0, burnt = 0, edges = 0, squares = 0;
  for (let y = top; y < top + TILE; y++) {
    for (let x = left, i = y * width + left; x < left + TILE; x++, i++) {
      const edge = grey[i - 1] + grey[i + 1] + grey[i - width] + grey[i + width] - 4 * grey[i];
      sum += grey[i];
      edges += edge;
      squares += edge * edge;
      if (grey[i] >= 252) burnt++;
    }
  }
  const n = TILE * TILE;
  return { mean: sum / n, burnt: burnt / n, variance: squares / n - (edges / n) ** 2 };
}
