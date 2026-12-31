import type { FormEvent, RefObject } from 'react'
import { ArrowUp, Clapperboard, Cloud, FileText, Images, Mic, Paperclip, Plus, Search, Square, X } from 'lucide-react'
import { IconButton } from './IconButton'

type Props = {
  composerRef: RefObject<HTMLDivElement | null>
  inputRef: RefObject<HTMLTextAreaElement | null>
  fileRef: RefObject<HTMLInputElement | null>
  uploadRef: RefObject<HTMLDivElement | null>
  draft: string
  file: File | null
  mic: boolean
  notice: string
  streaming: boolean
  uploadOpen: boolean
  onSubmit: (event?: FormEvent) => void
  onDraft: (value: string) => void
  onFile: (file: File | null) => void
  onToggleUpload: () => void
  onCloseUpload: () => void
  onToggleMic: () => void
  onDismissNotice: () => void
  onStop: () => void
}

export function ChatComposer(props: Props) {
  const { composerRef, inputRef, fileRef, uploadRef, draft, file, mic, notice, streaming, uploadOpen } = props
  return <div className="composer-outer" ref={composerRef}><div className="composer-width">
    {notice && <div className="notice" role="status">{notice}<button type="button" onClick={props.onDismissNotice} aria-label="Dismiss"><X size={14} /></button></div>}
    <form className="composer" onSubmit={props.onSubmit}>
      {file && <div className="attachment-chip"><FileText size={15} /><span>{file.name}</span><button type="button" aria-label="Remove attachment" onClick={() => { props.onFile(null); if (fileRef.current) fileRef.current.value = '' }}><X size={14} /></button></div>}
      <div className="composer-actions"><div className="composer-tools">
        <input ref={fileRef} type="file" hidden onChange={event => props.onFile(event.target.files?.[0] ?? null)} />
        <div className="upload-area" ref={uploadRef}>
          <button type="button" className="icon-button" aria-label={uploadOpen ? 'Close upload menu' : 'Open upload menu'} aria-expanded={uploadOpen} aria-controls="upload-menu" onClick={props.onToggleUpload}>{uploadOpen ? <X size={19} /> : <Plus size={21} />}</button>
          {uploadOpen && <div className="upload-menu" id="upload-menu" aria-label="Upload options">
            <div className="upload-sources">
              <button type="button" onClick={() => { props.onCloseUpload(); fileRef.current?.click() }}><Paperclip size={19} /><span>Files</span></button>
              <button type="button" disabled title="Not available in this preview"><Cloud size={19} /><span>Drive</span></button>
              <button type="button" disabled title="Not available in this preview"><Images size={19} /><span>Photos</span></button>
            </div>
            <div className="upload-tools">
              <button type="button" disabled title="Not available in this preview"><Images size={18} />Create image</button>
              <button type="button" disabled title="Not available in this preview"><Clapperboard size={18} />Create video</button>
              <button type="button" disabled title="Not available in this preview"><FileText size={18} />Canvas</button>
              <button type="button" disabled title="Not available in this preview"><Search size={18} />Deep research</button>
            </div>
            <p>File selection is a preview only. Cloud sources and tools are unavailable.</p>
          </div>}
        </div>
      </div>
      <textarea ref={inputRef} value={draft} onChange={event => { props.onDraft(event.target.value); event.target.style.height = 'auto'; event.target.style.height = `${Math.min(event.target.scrollHeight, 160)}px` }} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); props.onSubmit() } }} rows={1} placeholder="Ask NTT DATA AI..." aria-label="Message" />
      <div className="composer-end">
        <IconButton label={mic ? 'Turn off microphone preview' : 'Microphone preview'} className={mic ? 'mic-active' : ''} onClick={props.onToggleMic}><Mic size={19} /></IconButton>
        {streaming ? <IconButton className="send-button" label="Stop response" onClick={props.onStop}><Square size={16} fill="currentColor" /></IconButton> : draft.trim() && <button className="send-button send-appear" aria-label="Send message" type="submit"><ArrowUp size={20} /></button>}
      </div></div>
    </form>
    <p className="disclaimer">Simulated responses can be inaccurate. Nothing is sent to an AI provider.</p>
  </div></div>
}
