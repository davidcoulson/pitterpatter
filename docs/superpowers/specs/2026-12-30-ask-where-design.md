# An automation asks where a thing is

30 December 2026. The feedback card is tapped when somebody looks, and mostly when something looks wrong, so its counts lean
towards the times the models differ. A question that comes on a timer has no such lean. The timer, the phone and the hours are an
automation's; PitterPatter gives it the question, takes the answer, and says when the phone is in use.

## Two actions

`pitterpatter.ask_where` (`thing`: a thing as PitterPatter names it, or a person; `valid_for`: 90 seconds unless said, 10 to 300) returns what the card would draw for it now:

    {question: 5120934417283941, thing: robin_phone, name: Robin, expires: 1798639288.1, expires_in: 88, word: null,
     answers: [{answer: "1", label: Kitchen, floor: Ground, room: Kitchen, models: [published, raw]}, …]}

- The answers are grouped and labelled as the card's buttons, with the published one first (the card has the standard model's first, also where the 3D model is published). The Python that groups
  them and the page's are held together by one table of cases that both are tested on.
- For a person it is the thing that speaks for them now.
- Where the card would show no button there is no question: `question` is null, `answers` is empty and `word` says why (*not heard*,
  *not placed*, *away*). The same when the thing was placed more than half of `valid_for` ago, which leaves too little time to answer.
  A thing PitterPatter does not know is an error.

`pitterpatter.answer_where` (`question`, `thing`: the one asked about, `answer`: one of those numbers or `none`, and with `none` a `floor` and
`room` if known) keeps the answer: what each model said is what it said when it was asked, whatever it says by now. A second answer to a
question takes the place of the first.

It is taken for `valid_for` seconds from when the thing was placed, not from the asking; `expires` tells the automation. A notification is
read when its owner gets to it, and somebody who has walked to another room by then answers for that one: every model that was right would
count as wrong. The card's five minutes are for somebody who is looking at it.

The questions are in memory: after a restart, or once their thing is forgotten, they are gone, and an answer is refused.

## Counted apart

The answers go where the card's go, with `source: "asked"`: a tally of their own (`asked_where` beside `card` on
`sensor.pitterpatter_shadow_answers`, whose own `asked` is the count of floor disagreements), a key of their own in the store, so that an older
PitterPatter does not take them for taps, and `source` on the line of the election log. A tap on the card and an answer to a question about the same moment are two answers.

## Who may

Both are actions for administrators: Home Assistant refuses a call that names a user who is none, and takes one that names nobody. An
automation's actions name nobody, whoever set it off, so any automation or integration can ask and answer. The event of a notification's
button names the user of that phone, which the example checks. But any phone's app may send any such event, with any question in it. So an
answer has to name the thing that was asked about, which the automation has fixed, and a question's number cannot be guessed from another:
who is asked about their own phone does not answer for somebody else's.

## Whether the phone is in use

PitterPatter: Apple Devices reads two bits of what an Apple device broadcasts, and showed them only as attributes of a person's location
sensor. It gets entities, on the thing's own device:

- `binary_sensor.<thing>_pitterpatter_in_use` for an iPhone, iPad or Mac,
- `binary_sensor.<thing>_pitterpatter_unlocked` for an Apple Watch: on a wrist and unlocked.

They are for the things PitterPatter asks the add-on about: those that belong to a person. One is made when its bit has been seen *set*, so
a model that never sets it has no sensor that is always off, and comes back at a start from the entity registry. It is read every five
seconds, is unknown once the device has not been heard for two minutes, and is written when that changes. Its attributes (the status
byte, the flags byte, when it was last heard) are therefore those of the last change.
