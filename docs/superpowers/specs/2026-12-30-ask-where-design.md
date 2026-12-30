# An automation asks where a thing is

30 December 2026. The feedback card is tapped when somebody looks, and mostly when something looks wrong, so its counts lean
towards the times the models differ. A question that comes on a timer has no such lean. The timer, the phone and the hours are an
automation's; Sextant gives it the question, takes the answer, and says when the phone is in use.

## Two actions

`sextant.ask_where` (`thing`: a thing as Sextant names it, or a person) returns what the card would draw for it now:

    {question: 1798639200123, thing: robin_phone, name: Robin, expires: 1798639500.1, expires_in: 300, word: null,
     answers: [{answer: "1", label: Kitchen, floor: Ground, room: Kitchen, models: [published, raw]}, …]}

- The answers are grouped and labelled as the card's buttons, in their order: the published one is the first. The Python that groups
  them and the page's are held together by one table of cases that both are tested on.
- For a person it is the thing that speaks for them now.
- Where the card would show no button there is no question: `question` is null, `answers` is empty and `word` says why (*not heard*,
  *not placed*, *away*). A thing Sextant does not know is an error.

`sextant.answer_where` (`question`, `answer`: one of those numbers or `none`, and with `none` a `floor` and `room` if known) keeps the
answer: what each model said is what it said when it was asked, whatever it says by now. It is taken for five minutes after the asking,
the card's limit; `expires` tells the automation. A second answer to a question takes the place of the first.

The questions are in memory: after a restart they are gone, and an answer is refused.

## Counted apart

The answers go where the card's go, with `source: "asked"`: a tally of their own (`asked_where` beside `card` on
`sensor.sextant_shadow_answers`, whose own `asked` is the count of floor disagreements), a key of their own in the store, so that an older
Sextant does not take them for taps, and `source` on the line of the election log. A tap on the card and an answer to a question about the same moment are two answers.

## Who may

Both are actions for administrators. Home Assistant gives the event of a notification's button the user of that phone, and an
automation started by it acts for nobody: its actions are taken, whoever tapped. So no answer is refused, and nobody else can call the
actions themselves. That the button was pressed on the right phone is the automation's to check; the example does.

## Whether the phone is in use

Sextant: Apple Devices reads two bits of what an Apple device broadcasts, and showed them only as attributes of a person's location
sensor. It gets entities, on the thing's own device:

- `binary_sensor.<thing>_sextant_in_use` for an iPhone, iPad or Mac,
- `binary_sensor.<thing>_sextant_unlocked` for an Apple Watch: on a wrist and unlocked.

They are for the things Sextant asks the add-on about: those that belong to a person. One is made when its bit has been seen *set*, so
a model that never sets it has no sensor that is always off, and comes back at a start from the entity registry. It is read every five
seconds, is unknown once the device has not been heard for two minutes, and is written when that changes. Its attributes (the status
byte, the flags byte, when it was last heard) are therefore those of the last change.
