const SIZE = 192; // 48 px on the page, sharp on any phone

/** The middle square of a picture as a small base64 JPEG (without the `data:` prefix). */
export async function toAvatar(file: Blob): Promise<string> {
  const image = await createImageBitmap(file);
  const side = Math.min(image.width, image.height);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = SIZE;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('no canvas');
  ctx.fillStyle = '#141a22'; // the page's background, behind a transparent PNG
  ctx.fillRect(0, 0, SIZE, SIZE);
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(
    image,
    (image.width - side) / 2,
    (image.height - side) / 2,
    side,
    side,
    0,
    0,
    SIZE,
    SIZE,
  );
  image.close();
  return canvas.toDataURL('image/jpeg', 0.85).split(',')[1]!;
}
