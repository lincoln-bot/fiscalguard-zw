// Local-only checks on a bounded thumbnail. Warnings never block manual review.
export function assess(data: Uint8ClampedArray, w: number, h: number) {
  const gray = new Float32Array(w * h);
  let sum = 0,
    edge = 0,
    sharp = 0,
    text = 0;
  for (let i = 0; i < gray.length; i++) {
    gray[i] =
      0.299 * data[i * 4] + 0.587 * data[i * 4 + 1] + 0.114 * data[i * 4 + 2];
    sum += gray[i];
  }
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const lap =
        4 * gray[i] - gray[i - 1] - gray[i + 1] - gray[i - w] - gray[i + w];
      sharp += lap * lap;
      if (Math.abs(lap) > 40) {
        text++;
        if (x < 4 || y < 4 || x >= w - 4 || y >= h - 4) edge++;
      }
    }
  }
  const warnings: string[] = [];
  if (sum / gray.length < 85)
    warnings.push("Dark photo. Move to brighter, even light.");
  if (sharp / gray.length < 70 || Math.min(w, h) < 240)
    warnings.push("Possibly blurry. Hold steady and tap to focus.");
  if (edge > Math.max(15, text * 0.025))
    warnings.push("Edges may be cut off. Include the full header and footer.");
  return warnings;
}

export async function inspectPhoto(file: File) {
  if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) return [];
  try {
    const im = await createImageBitmap(file);
    try {
      const canvas = document.createElement("canvas");
      const scale = Math.min(1, 900 / Math.max(im.width, im.height));
      canvas.width = Math.max(1, Math.round(im.width * scale));
      canvas.height = Math.max(1, Math.round(im.height * scale));
      const ctx = canvas.getContext("2d");
      if (!ctx) throw Error();
      ctx.drawImage(im, 0, 0, canvas.width, canvas.height);
      return assess(
        ctx.getImageData(0, 0, canvas.width, canvas.height).data,
        canvas.width,
        canvas.height,
      );
    } finally {
      im.close();
    }
  } catch {
    return [
      "Cannot check image quality on this device. Check focus and edges before sending.",
    ];
  }
}
