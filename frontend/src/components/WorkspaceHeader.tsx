import type { RefObject } from 'react'
import { Check, ChevronDown } from 'lucide-react'

export function WorkspaceHeader({ models, model, modelOpen, pickerRef, triggerRef, onToggle, onSelect }: {
  models: readonly string[]
  model: string
  modelOpen: boolean
  pickerRef: RefObject<HTMLDivElement | null>
  triggerRef: RefObject<HTMLButtonElement | null>
  onToggle: () => void
  onSelect: (model: string) => void
}) {
  return <header className="header">
    <div className="header-left">
      <div className="model-picker" ref={pickerRef}>
        <button ref={triggerRef} type="button" className="model-trigger" aria-label={`Select model, current: ${model}`} aria-expanded={modelOpen} aria-controls="model-options" onClick={onToggle}>
          <span>{model}</span><ChevronDown size={15} aria-hidden="true" />
        </button>
        {modelOpen && <div className="model-options" id="model-options" role="group" aria-label="Select model">
          {models.map(name => <button key={name} type="button" aria-pressed={model === name} onClick={() => onSelect(name)}>
            <span>{name}</span>{model === name && <Check size={16} aria-hidden="true" />}
          </button>)}
        </div>}
      </div>
    </div>
    <div className="header-right"><span className="preview-label"><span className="status-dot" />Preview mode</span><span className="avatar" aria-label="Profile: Alex Morgan" title="Alex Morgan">AM</span></div>
  </header>
}
