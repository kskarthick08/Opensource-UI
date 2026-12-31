/** Backend routes. Dynamic path segments are encoded by these builders. */
export const API_BASE_PATH = '/api'
export const DEFAULT_DEV_API_ORIGIN = 'http://localhost:8000'

const segment = (value: string): string => encodeURIComponent(value)

export const API_PATHS = {
  auth: {
    login: '/auth/login',
    register: '/auth/register',
    refresh: '/auth/refresh',
    logout: '/auth/logout',
    me: '/auth/me',
    forgotPassword: '/auth/forgot-password',
    resetPassword: '/auth/reset-password',
    verifyEmail: '/auth/verify-email',
    resendVerification: '/auth/resend-verification',
    mfaVerify: '/auth/mfa/verify',
    mfaEnroll: '/auth/mfa/enroll',
    changePassword: '/auth/change-password',
  },
  chat: {
    model: '/chat/model',
    checkModel: '/chat/model/check',
    discoverModels: '/chat/model/discover',
    threads: '/chat/threads',
    thread: (id: string) => `/chat/threads/${segment(id)}`,
    turns: (id: string) => `/chat/threads/${segment(id)}/turns`,
    stream: (id: string) => `/chat/threads/${segment(id)}/stream`,
    documents: '/chat/documents',
    document: (id: string) => `/chat/documents/${segment(id)}`,
    memory: '/chat/memory',
    memorySettings: '/chat/memory/settings',
    memoryExtraction: '/chat/memory/extraction',
    memoryEntry: (key: string) => `/chat/memory/${segment(key)}`,
  },
} as const

export function apiUrl(path: string): string {
  return `${API_BASE_PATH}${path}`
}
