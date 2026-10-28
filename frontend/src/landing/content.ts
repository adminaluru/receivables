// All words on the public landing page, in one place, so copy can change without touching layout.
// Rule: no invented customers, logos, testimonials or statistics.

// "/#..." so the same links work from the privacy notice page too.
export const NAV_LINKS = [
  { label: 'The line', href: '/#the-line' },
  { label: "One invoice's journey", href: '/#journey' },
  { label: 'Your team', href: '/#your-team' },
  { label: 'Contact', href: '/#contact' },
]

export const HERO = {
  eyebrow: 'PUNCH TO PAID, FOR STAFFING AND CONSULTING FIRMS',
  title: 'Every hour worked becomes money in the bank.',
  sub: 'follows each hour from the punch to the payment. It checks POs, chases approvals and meets every '
    + "invoice deadline, so your team doesn't have to.",
  tagline: 'Agents do the chasing. You make the calls.',
}

/** The six stations of the line, for one example month (dates are illustrative). */
export const STATIONS = [
  { name: 'Punched in', when: 'Mar 2', line: "Hours are logged each day, from the client's timesheet or your consultant's." },
  { name: 'Week approved', when: 'Mar 6', line: 'The client approves the week; friendly reminders go out until they do.' },
  { name: 'PO checked', when: 'Mar 9', line: "Hours are matched to the purchase order before they're billed." },
  { name: 'Invoice built', when: 'Mar 31', line: 'Rates, overtime and expenses applied exactly as the contract says.' },
  { name: 'Submitted', when: 'Apr 1', line: "Sent through the client's portal or inbox, ahead of the deadline." },
  { name: 'Paid', when: 'Apr 30', line: 'The payment is matched to the invoice, and the hour is closed.' },
]

export const JOURNEY = [
  { title: 'Hours and receipts captured', who: 'Consultant: a minute a day',
    text: 'Consultants log hours and snap receipts. Agents read them and flag anything that looks wrong.' },
  { title: 'Approvals gathered', who: 'Client: one click',
    text: 'Each week goes to the right approver, with follow-ups until it is signed off.' },
  { title: 'Purchase orders protected', who: 'Agents: automatic',
    text: "Every hour is checked against the PO's remaining budget and end date, with a warning before it runs out." },
  { title: 'Invoices built right the first time', who: 'You: review and send',
    text: "Rates, overtime, expenses and the client's invoice rules are applied before you see the draft." },
  { title: 'Deadlines never missed', who: 'Agents: on schedule',
    text: "Each client's submission window is tracked, so invoices go out on time." },
  { title: 'Payments collected with grace', who: 'You: decide on exceptions',
    text: 'Payments are matched to invoices, and late ones are followed up politely, in your words.' },
]

export const STOP_DOING = [
  'Chasing timesheet approvals by email',
  'Checking hours against purchase orders in spreadsheets',
  'Rebuilding invoices a client sent back',
  'Watching portal deadlines on a calendar',
  'Writing the same payment reminder again',
]

export const KEEP_DOING = [
  'Decide the exceptions',
  'Approve what goes out',
  'Keep client relationships warm',
  'Grow the business',
]

export const RULE_CARDS = [
  { title: 'Your contracts', text: "Rates, overtime terms, PO limits, invoice formats and deadlines, as you've agreed them." },
  { title: 'Exact rules', text: 'Turned into precise, readable rules you can check line by line.' },
  { title: 'Six agents', text: 'Each agent follows those rules for one part of the line, from the punch to the payment.' },
  { title: 'You', text: 'You set the rules, see every action, and make the calls that matter.', highlight: true },
]

export const PROMISES = [
  { title: 'Nothing billable slips through', text: 'Every approved hour and receipt finds its way onto an invoice.' },
  { title: 'No deadline missed', text: "Each client's submission window is tracked and met." },
  { title: 'Built for vendor chains', text: 'Works when you bill through a prime vendor or a managed service provider.' },
  { title: 'Every action explained', text: 'Each step an agent takes is recorded with its reason, for you to review.' },
  { title: 'Your data walled off', text: "Your firm's data is kept apart from every other firm's." },
  { title: 'On any device', text: 'Consultants and approvers work from a phone as easily as from a desk.' },
]
