/** A criterion about when work was handed in, answered from the dates (lib/handInTime.js, BUILD_NOTES Entry 182). */
const test = require('node:test');
const assert = require('node:assert/strict');
const { isHandInTime, timeVerdict } = require('../lib/handInTime');
const { buildReport } = require('../lib/coverageReport');

const ONLY_TIME = [
  'Submitted in time', 'Timely submission', 'Timely submission (2)', 'TIMELY SUBMISSION (2 marks)', 'Submission on time.',
  'On-time submission', 'The report is submitted on time', 'Handed in on time', 'Work handed in before the deadline',
  'Submitted by the due date', 'Submitted within the deadline', 'Timeliness of submission', 'Punctual submission',
  'Timely submission: submitted in time', 'Meets the deadline', 'The assignment was turned in by the deadline', 'Meets the submission deadline'
];
const NOT_ONLY_TIME = [
  'Submitted on time with references', 'Submitted in time and well organised', 'The scheduler meets the deadline',
  'Explains how the system responds on time', 'Runs in O(n) time', 'Submitted in PDF format', 'Submission', 'Timely',
  'Submitted within one week', 'Late submission', 'Less than one week late', 'Timely feedback from users', 'Project is on time',
  'Manages time well', 'Time complexity is stated', 'Submission includes a README', 'Not submitted on time', '', null
];
for (const text of ONLY_TIME) test(`about the hand-in's time: ${text}`, () => assert.equal(isHandInTime(text), true));
for (const text of NOT_ONLY_TIME) test(`left to the model: ${text}`, () => assert.equal(isHandInTime(text), false));

const C = { id: 'k3', text: 'Submitted in time', marks: 2 };
const DUE = '2026-12-10T11:30:00Z';

test('on time is Met, late is Not found, and both dates are cited each time', () => {
  for (const [submittedAt, verdict] of [['2026-12-03T08:00:00Z', 'met'], [DUE, 'met'], ['2026-12-10T11:30:00.001Z', 'not_found']]) {
    const v = timeVerdict(C, { submittedAt, dueAt: DUE });
    assert.equal(v.verdict, verdict, submittedAt);
    assert.deepEqual(v.evidence.map((e) => e.where), ['Submission date', 'Due date']);
    assert.equal(v.evidence[1].quote, 'Due Thu 10 Dec 2026, 5:00 pm IST');
    assert.equal(v.suggestedMarks, null, 'how many marks lateness costs is the mentor\'s');
  }
  assert.equal(timeVerdict(C, { submittedAt: '2026-12-03T08:00:00Z', dueAt: DUE }).evidence[0].quote, 'Handed in Thu 3 Dec 2026, 1:30 pm IST');
});

test('either date absent, or not a date, is Can\'t assess, says which, and cites the one there is', () => {
  for (const [dates, said, cited] of [
    [{ submittedAt: null, dueAt: DUE }, 'there is not a submission date to compare', ['Due date']],
    [{ submittedAt: DUE, dueAt: undefined }, 'there is not a due date to compare', ['Submission date']],
    [{ submittedAt: 'soon', dueAt: null }, 'there is not a submission date or a due date to compare', []]
  ]) {
    const v = timeVerdict(C, dates);
    assert.deepEqual([v.verdict, v.label, v.reasonText], ['cant_assess', "Can't assess", said]);
    assert.deepEqual(v.evidence.map((e) => e.where), cited);
  }
});

test('the report shows both dates as the evidence, late ones included', () => {
  const result = { verdicts: [timeVerdict(C, { submittedAt: '2026-12-11T08:00:00Z', dueAt: DUE })] };
  const d = buildReport({ student: {}, mentor: {}, mentorship: { topic: 'T' }, period: null,
    items: [{ assignment: { title: 'A' }, submission: null, late: true, result }] });
  assert.deepEqual(d.sections[0].criteria[0].evidence, [
    { quote: 'Handed in Fri 11 Dec 2026, 1:30 pm IST', where: 'Submission date' }, { quote: 'Due Thu 10 Dec 2026, 5:00 pm IST', where: 'Due date' }
  ]);
});
