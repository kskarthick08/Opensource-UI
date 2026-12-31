export type Role = 'user' | 'assistant'

export interface ChatMessage {
  id: string
  role: Role
  content: string
}

export interface Chat {
  id: string
  title: string
  pinned: boolean
  updatedAt: number
  messages: ChatMessage[]
}

const message = (id: string, role: Role, content: string): ChatMessage => ({ id, role, content })
const now = Date.now()

/** Fictional content for UI design and interaction testing. */
export const mockChats: Chat[] = [
  {
    id: 'python', title: 'A cleaner Python data pipeline', pinned: true, updatedAt: now - 3600000,
    messages: [
      message('p1', 'user', 'How can I group transactions by customer in Python?'),
      message('p2', 'assistant', `You can use a \`defaultdict\` to keep the transformation readable.

\`\`\`python
from collections import defaultdict

def totals_by_customer(transactions):
    totals = defaultdict(float)
    for transaction in transactions:
        totals[transaction["customer"]] += transaction["amount"]
    return dict(totals)

transactions = [
    {"customer": "Ava", "amount": 24.50},
    {"customer": "Ava", "amount": 18.00},
    {"customer": "Leo", "amount": 31.00},
]

print(totals_by_customer(transactions))
\`\`\`

For currency, use **\`Decimal\` instead of floats** to avoid rounding surprises.`),
      message('p3', 'user', 'What would you test before using this in a report?'),
      message('p4', 'assistant', `I'd start with these cases:

- An empty list returns an empty dictionary.
- Multiple transactions for one customer are summed correctly.
- Zero and negative amounts are handled as expected.
- Missing or invalid customer and amount fields produce a useful error.

Then compare a small fixture against totals calculated independently.`),
    ],
  },
  {
    id: 'compare', title: 'Compare research methods', pinned: false, updatedAt: now - 86400000,
    messages: [
      message('c1', 'user', 'Compare interviews, surveys, and usability tests for a product team.'),
      message('c2', 'assistant', `Each method answers a different question. Use them together when possible.

| Method | Best for | Typical output | Watch out for |
| --- | --- | --- | --- |
| Interviews | Understanding motivations | Themes and quotes | Small, nonrepresentative samples |
| Surveys | Measuring patterns at scale | Quantitative trends | Ambiguous questions |
| Usability tests | Observing task friction | Issues and task outcomes | Testing an unrealistic scenario |

**A practical sequence:** interview to explore, test a prototype, then use a survey to validate how widespread a pattern is.`),
    ],
  },
  {
    id: 'brief', title: 'Launch brief for a new workspace', pinned: false, updatedAt: now - 172800000,
    messages: [
      message('b1', 'user', 'Help me outline a launch brief for an internal knowledge workspace.'),
      message('b2', 'assistant', `## Launch brief

**Goal:** Help colleagues find trustworthy answers without searching across multiple tools.

**Audience:** Customer-facing teams and internal operations.

### First release
1. Search approved knowledge sources.
2. Show a source alongside each answer.
3. Let people flag an answer for review.

### Measures of success
- Search-to-answer completion rate
- Time to find a useful source
- Feedback volume and unresolved content gaps

Before launch, confirm content owners, access permissions, and a process for keeping sources current.`),
    ],
  },
  {
    id: 'typescript', title: 'Type-safe API responses', pinned: false, updatedAt: now - 259200000,
    messages: [
      message('t1', 'user', 'Show me a simple TypeScript result type for API calls.'),
      message('t2', 'assistant', `A discriminated union keeps the success and error paths explicit:

\`\`\`typescript
type Result<T> =
  | { ok: true; data: T }
  | { ok: false; error: string };

function describe<T>(result: Result<T>): string {
  if (!result.ok) return result.error;
  return JSON.stringify(result.data);
}
\`\`\`

The \`ok\` field lets TypeScript narrow the type. For data received over the network, validate the response at runtime too.`),
    ],
  },
  {
    id: 'meeting', title: 'Quarterly planning notes', pinned: false, updatedAt: now - 345600000,
    messages: [
      message('m1', 'user', 'Summarize these notes: improve onboarding; measure completion; Maya to interview five users; revisit in two weeks.'),
      message('m2', 'assistant', `### Planning summary

- **Priority:** Improve onboarding.
- **Measure:** Track completion through the flow.
- **Action:** Maya will interview five users.
- **Follow-up:** Revisit findings in two weeks.

The notes don't specify a target completion rate or a date for the interviews; confirm those before turning this into a delivery plan.`),
    ],
  },
  {
    id: 'ideas', title: 'Ideas for a team learning hour', pinned: false, updatedAt: now - 432000000,
    messages: [
      message('i1', 'user', 'Brainstorm a few low-pressure formats for a team learning hour.'),
      message('i2', 'assistant', `Here are a few formats that don't require a polished presentation:

- **Show and tell:** Share one useful tool or shortcut in five minutes.
- **Problem clinic:** Bring a real blocker and explore it together.
- **Article club:** Read a short piece beforehand and discuss one question.
- **Quiet co-working:** Spend 30 minutes learning, then share takeaways.

Rotate the format and let participation be optional to keep it welcoming.`),
    ],
  },
]

export const suggestions = [
  { label: 'Create', title: 'Make a plan', prompt: 'Help me create a practical plan for a new project.', icon: 'plan' },
  { label: 'Explore', title: 'Learn something new', prompt: 'Explain a complex topic in simple terms with an example.', icon: 'learn' },
  { label: 'Write', title: 'Find the right words', prompt: 'Help me write a clear and friendly project update.', icon: 'write' },
  { label: 'Code', title: 'Work through an idea', prompt: 'Walk me through a small TypeScript coding example.', icon: 'code' },
] as const

export function mockReply(prompt: string): string {
  const text = prompt.toLowerCase()
  if (/code|typescript|python|program/.test(text)) {
    return `Here’s a small starting point you can adapt:

\`\`\`typescript
function makePlan(goal: string): string[] {
  return [
    \`Clarify the goal: \${goal}\`,
    "Break the work into small steps",
    "Test the result and improve it",
  ];
}
\`\`\`

Start with a focused example, then add validation and tests for the inputs you expect.`
  }
  if (/summar|notes|meeting/.test(text)) {
    return `### A useful structure

- **Purpose:** State the main goal in one sentence.
- **Key points:** Group related details into a short list.
- **Next steps:** Assign owners and dates where they are known.

Share the actual notes when you're ready to turn this structure into a specific summary.`
  }
  return `Here’s a practical place to start:

1. **Clarify the outcome.** Decide who this is for and what success looks like.
2. **Gather the essentials.** Identify the information and constraints that matter.
3. **Make a first draft.** Keep it small enough to get feedback quickly.
4. **Review and refine.** Check what worked, note open questions, and adjust.

This is a simulated response for the local UI preview; it is not generated by a live model.`
}
