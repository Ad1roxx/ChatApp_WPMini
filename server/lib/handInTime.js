/**
 * A criterion about WHEN work was handed in ("Submitted in time"), answered from the submission date and the due
 * date, with no model call (the human, 2026-12-03; BUILD_NOTES Entry 182). S8 reads the hand-in's content, which
 * says nothing about when it arrived, so the model always said Not found.
 *
 * Which criteria: only those that ask about nothing else. Every word must be one this rule knows, and together they
 * must say "handed in" and "on time" (or "meets the deadline"). One other word ("submitted on time with references",
 * "the scheduler meets the deadline", "within one week") and the criterion goes to the model as before: answering
 * half of a criterion from a date would be wrong.
 */
const { formatTime } = require('./agentTime');

const words = (text) =>
  String(text || '')
    .toLowerCase()
    .replace(/\(\s*\d+(\.\d+)?\s*(marks?|points?)?\s*\)/g, ' ') // "(2 marks)"
    .replace(/[-‐‑–—/:;,.()"'’]/g, ' ')
    .split(/\s+/)
    .filter(Boolean);

const HANDED_IN = /\b(submit|submits|submitted|submission|hand(s|ed)? in|turn(s|ed)? in)\b/;
const ON_TIME = /\b(timely|timeliness|punctual|punctually|(on|in) time|(by|before|within|meets|met|meeting) (the )?(due date|deadline|submission date|submission deadline|given time|time limit))\b/;
const DEADLINE_MET = /\b(meets|met|meeting) (the )?(submission )?deadline\b/;
// Every word a criterion about nothing but the hand-in's time may use.
const KNOWN = new Set(
  ('timely timeliness punctual punctually on in time by before within meets met meeting the due date deadline given limit ' +
    'submit submits submitted submission hand hands handed turn turns turned ' +
    'a an is was be been are of for to student students their must should ' +
    'assignment report work project file files document presentation ppt slides hand').split(' ')
);

/** Whether this criterion asks only when the work was handed in. */
function isHandInTime(text) {
  const list = words(text);
  if (list.length === 0 || !list.every((w) => KNOWN.has(w))) return false;
  const line = list.join(' ');
  return DEADLINE_MET.test(line) || (HANDED_IN.test(line) && ON_TIME.test(line));
}

const asDate = (value) => {
  const at = value ? new Date(value) : null;
  return at && !Number.isNaN(at.getTime()) ? at : null;
};

/**
 * The verdict, in the shape every other verdict has: Met when handed in by the due date, Not found when after it,
 * Can't assess when either date is not there. Both dates are cited. No marks are suggested: how many a late hand-in
 * loses is the rubric's and the mentor's.
 */
function timeVerdict(criterion, { submittedAt, dueAt }) {
  const handedIn = asDate(submittedAt);
  const due = asDate(dueAt);
  const evidence = [];
  if (handedIn) evidence.push({ handle: 'D1', quote: `Handed in ${formatTime(handedIn)}`, where: 'Submission date' });
  if (due) evidence.push({ handle: 'D2', quote: `Due ${formatTime(due)}`, where: 'Due date' });
  const base = {
    criterionId: criterion.id, criterion: criterion.text, present: '', absent: '', reason: null, reasonText: null,
    evidence, strippedCitations: [], suggestedMarks: null, maxMarks: criterion.marks ?? null, suggestion: true, offered: []
  };
  if (!handedIn || !due) {
    const gone = [!handedIn && 'a submission date', !due && 'a due date'].filter(Boolean).join(' or ');
    return { ...base, verdict: 'cant_assess', label: "Can't assess", reason: 'no_date', reasonText: `there is not ${gone} to compare` };
  }
  if (handedIn.getTime() <= due.getTime()) {
    return { ...base, verdict: 'met', label: 'Met', present: 'Handed in by the due date.' };
  }
  return { ...base, verdict: 'not_found', label: 'Not found in submission', absent: 'It was handed in after the due date.' };
}

module.exports = { isHandInTime, timeVerdict };
