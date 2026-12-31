/** Client-side checks that mirror the server limits (doc 05, 5.6). The server stays the authority; this only saves a round trip. */
export const MAX_ATTACHMENTS = 10
export const MAX_FILE_BYTES = 25 * 1024 * 1024

export interface FileLike {
  name: string
  size: number
}

/** Returns an error message, or null when the file may be uploaded. */
export function validateAttachment(file: FileLike, currentCount: number): string | null {
  if (currentCount >= MAX_ATTACHMENTS) return `You can attach up to ${MAX_ATTACHMENTS} files per message.`
  if (file.size === 0) return `${file.name} is empty.`
  if (file.size > MAX_FILE_BYTES) return `${file.name} is larger than 25 MB.`
  return null
}

export interface PendingAttachment {
  key: string
  name: string
  status: 'uploading' | 'ready' | 'error'
  uploadId?: string
  kind?: string
  error?: string
}

/** The body entries to send: only fully uploaded files. */
export function readyUploadIds(items: PendingAttachment[]): Array<{ upload_id: string }> {
  return items.filter((a) => a.status === 'ready' && a.uploadId).map((a) => ({ upload_id: a.uploadId as string }))
}

export function hasPendingUpload(items: PendingAttachment[]): boolean {
  return items.some((a) => a.status === 'uploading')
}
