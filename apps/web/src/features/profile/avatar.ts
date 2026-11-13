/**
 * A picture made into an avatar before it leaves the browser: the middle square, 256 pixels a
 * side, as a JPEG. A phone photo is several megabytes; what the round avatar shows is a few
 * dozen kilobytes, and the server refuses anything that is plainly not an avatar.
 */
export const AVATAR_SIDE = 256

export async function squareAvatar(file: File, side = AVATAR_SIDE): Promise<File> {
  let bitmap: ImageBitmap
  try {
    bitmap = await createImageBitmap(file)
  } catch {
    throw new Error('That picture could not be read. Try a JPG or PNG.')
  }
  const square = Math.min(bitmap.width, bitmap.height)
  const canvas = document.createElement('canvas')
  canvas.width = side
  canvas.height = side
  const g = canvas.getContext('2d')
  if (!g) throw new Error('This browser could not prepare the picture.')
  g.imageSmoothingQuality = 'high'
  g.drawImage(
    bitmap,
    (bitmap.width - square) / 2,
    (bitmap.height - square) / 2,
    square,
    square,
    0,
    0,
    side,
    side,
  )
  bitmap.close()
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.9))
  if (!blob) throw new Error('This browser could not prepare the picture.')
  return new File([blob], 'avatar.jpg', { type: 'image/jpeg' })
}
