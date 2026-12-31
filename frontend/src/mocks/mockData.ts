import type { Model, Thread, User } from '../services/api'

/** Fictional preview data. It is never sent to the backend in mock mode. */
export const mockUser: User = {
  id: 'preview-user',
  email: 'alex.morgan@example.com',
  display_name: 'Alex Morgan',
  role: 'admin',
}

export const mockModel: Model = {
  available: true,
  provider: 'OpenAI',
  model: 'Workspace Assistant',
  allowed_models: ['Workspace Assistant', 'Creative Assistant', 'Analytical Assistant'],
  fallback_model: null,
  streaming: true,
  accepts_image_input: true,
}

export const mockThreads: Thread[] = [
  {
    id: 'project-brief', title: 'Project kickoff and next steps', revision: 2,
    created_at: '2026-11-18T09:00:00Z', updated_at: '2026-11-20T10:30:00Z',
    messages: [
      { id: 'brief-1', position: 0, role: 'user', text: 'Summarize the launch plan for our customer experience workspace.', truncated: false },
      { id: 'brief-2', position: 1, role: 'model', text: 'The launch is focused on a simpler, more connected customer experience.\n\nFirst, validate the main journeys with a small pilot group and gather feedback from support and operations. Next, prioritize accessibility, performance, and clear ownership of open issues. Finally, prepare a phased rollout with weekly adoption and satisfaction reviews.\n\nSuggested next step: schedule a 30-minute kickoff with the product, design, engineering, and support leads.', truncated: false },
      { id: 'brief-3', position: 2, role: 'user', text: 'What should we measure during the pilot?', truncated: false },
      { id: 'brief-4', position: 3, role: 'model', text: 'Track task completion, time to first successful outcome, weekly active users, support requests, and qualitative feedback. Compare the results with the current workflow, and review accessibility issues alongside adoption rather than treating them as a separate milestone.', truncated: false },
    ],
  },
  {
    id: 'meeting-notes', title: 'Meeting notes: quarterly planning', revision: 1,
    created_at: '2026-11-16T13:00:00Z', updated_at: '2026-11-17T16:15:00Z',
    messages: [
      { id: 'meeting-1', position: 0, role: 'user', text: 'Turn these planning notes into a clear set of actions for the team.', truncated: false },
      { id: 'meeting-2', position: 1, role: 'model', text: 'The team agreed to improve onboarding, reduce repetitive support work, and share progress more frequently.\n\nMaya will draft the onboarding flow. Daniel will review support trends and propose the first automation candidates. Priya will publish a concise status update every Friday.\n\nThe main risk is limited research capacity. Confirm the pilot participants before committing to a launch date.', truncated: false },
    ],
  },
  {
    id: 'empty-draft', title: 'New research draft', revision: 0,
    created_at: '2026-11-12T10:00:00Z', updated_at: '2026-11-12T10:00:00Z', messages: [],
  },
]

export const mockDocuments = [
  { id: 'doc-1', title: 'Customer experience research summary', content: 'Fictional research notes for the workspace preview.' },
  { id: 'doc-2', title: 'Quarterly planning brief', content: 'Fictional priorities, milestones, and team actions.' },
  { id: 'doc-3', title: 'Accessibility review checklist', content: 'Fictional accessibility review notes.' },
]

export const mockMemories = [
  { key: 'communication_style', value: 'Prefer concise summaries followed by clear next steps.' },
  { key: 'team_context', value: 'Working with product, design, engineering, and support.' },
]

export function mockReply(prompt: string): string {
  const subject = prompt.trim().replace(/\s+/g, ' ').slice(0, 100)
  return `Here is a practical starting point for “${subject}”.\n\nStart by clarifying the goal and identifying who will use the outcome. Gather the most relevant information, then organize it into a short summary, key considerations, and recommended next steps.\n\nFor the next iteration, invite feedback from the people closest to the work and adjust the plan based on what you learn.\n\nThis is a simulated response generated locally for the UI preview.`
}
