/**
 * Icons — Clean SVG icon library matching the latest ChatGPT style.
 * All icons use 1.5px stroke, rounded caps/joins, currentColor fill/stroke.
 * Default size: 20x20. Pass size prop to override.
 */
import React from 'react'

interface IconProps {
  size?: number
  color?: string
  style?: React.CSSProperties
  title?: string
}

const defaults = (size = 20, color = 'currentColor') => ({
  width: size,
  height: size,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: color,
  strokeWidth: '1.75',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
})

// ---- Hamburger / Menu ----
export const MenuIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <line x1="3" y1="6" x2="21" y2="6" />
    <line x1="3" y1="12" x2="21" y2="12" />
    <line x1="3" y1="18" x2="21" y2="18" />
  </svg>
)

// ---- Edit / Pencil ----
export const EditIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" />
    <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" />
  </svg>
)

// ---- Plus / New ----
export const PlusIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <line x1="12" y1="5" x2="12" y2="19" />
    <line x1="5" y1="12" x2="19" y2="12" />
  </svg>
)

// ---- Send / Arrow Up ----
export const SendIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style} fill={color || 'currentColor'} stroke="none">
    <path d="M12 20V4M5 11l7-7 7 7" strokeWidth="1.75" stroke={color || 'currentColor'} fill="none" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

// ---- Copy ----
export const CopyIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
  </svg>
)

// ---- Check (copied confirmation) ----
export const CheckIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <polyline points="20 6 9 17 4 12" />
  </svg>
)

// ---- ThumbsUp ----
export const ThumbsUpIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3H14z" />
    <path d="M7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3" />
  </svg>
)

// ---- ThumbsDown ----
export const ThumbsDownIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3H10z" />
    <path d="M17 2h2.67A2.31 2.31 0 0 1 22 4v7a2.31 2.31 0 0 1-2.33 2H17" />
  </svg>
)

// ---- Refresh / Regenerate ----
export const RefreshIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <polyline points="23 4 23 10 17 10" />
    <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
  </svg>
)

// ---- Paperclip / Attach ----
export const PaperclipIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
  </svg>
)

// ---- Search ----
export const SearchIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <circle cx="11" cy="11" r="8" />
    <line x1="21" y1="21" x2="16.65" y2="16.65" />
  </svg>
)

// ---- Microphone ----
export const MicIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
    <line x1="12" y1="19" x2="12" y2="23" />
    <line x1="8" y1="23" x2="16" y2="23" />
  </svg>
)

// ---- Sparkle / AI logo (ChatGPT style) ----
export const SparkleIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style} stroke="none" fill={color || 'currentColor'}>
    <path d="M12 2l2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2z" />
  </svg>
)

// ---- Key ----
export const KeyIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4" />
  </svg>
)

// ---- Plugin / Plug-and-wire icon ----
export const PlugIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    {/* Plug body */}
    <path d="M12 2v3" />
    <path d="M8 2v3" />
    {/* Plug head */}
    <path d="M6 5h8a1 1 0 0 1 1 1v3a5 5 0 0 1-10 0V6a1 1 0 0 1 1-1z" />
    {/* Wire going down */}
    <path d="M10 14v2a2 2 0 0 0 2 2h0a2 2 0 0 0 2-2v-2" />
    <path d="M14 16h2" />
    <path d="M14 19h2" />
  </svg>
)

// ---- Rotate / Refresh simple ----
export const RotateIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M3 2v6h6" />
    <path d="M21 12A9 9 0 0 0 6 5.3L3 8" />
    <path d="M21 22v-6h-6" />
    <path d="M3 12a9 9 0 0 0 15 6.7l3-2.7" />
  </svg>
)

// ---- ChevronDown ----
export const ChevronDownIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <polyline points="6 9 12 15 18 9" />
  </svg>
)

// ---- More / Ellipsis ----
export const MoreIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <circle cx="12" cy="12" r="1" fill={color || 'currentColor'} stroke="none" />
    <circle cx="19" cy="12" r="1" fill={color || 'currentColor'} stroke="none" />
    <circle cx="5" cy="12" r="1" fill={color || 'currentColor'} stroke="none" />
  </svg>
)

// ---- User ----
export const UserIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
    <circle cx="12" cy="7" r="4" />
  </svg>
)

// ---- Robot / AI Agent ----
export const BotIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <rect x="3" y="11" width="18" height="10" rx="2" />
    <circle cx="12" cy="5" r="2" />
    <path d="M12 7v4" />
    <line x1="8" y1="16" x2="8" y2="16" strokeWidth="2.5" strokeLinecap="round" />
    <line x1="16" y1="16" x2="16" y2="16" strokeWidth="2.5" strokeLinecap="round" />
  </svg>
)

// ---- Globe / Web search ----
export const GlobeIcon = ({ size, color, style }: IconProps) => (
  <svg {...defaults(size, color)} style={style}>
    <circle cx="12" cy="12" r="10" />
    <line x1="2" y1="12" x2="22" y2="12" />
    <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
  </svg>
)
